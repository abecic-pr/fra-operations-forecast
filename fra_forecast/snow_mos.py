"""Forecast-trained snow model (MOS) for FRA: learns from what ICON really forecast 0-2 days ahead.

snow-pp-v1 learned precipitation type from measured temperatures; at forecast time it only
sees ICON's forecast, which can be 1-2 °C off. This model is trained on archived forecasts
from the Open-Meteo Previous Runs API (icon_seamless, the model the app uses live):
for every hour, the value from the latest run (day 0), the run one day earlier (day 1)
and two days earlier (day 2). ICON's own errors are therefore part of the training data.

Target: the same weather event as snow-pp-v1 (winter precipitation at DWD 01420 in the hour
ending at the valid time); it is not a Fraport winter-service order.
Train: winter 2023/24 (from March 2024, where the archive starts) and 2024/25.
Test:  winter 2025/26 (October-April), never used for fitting; 2026/27 so far is reported apart.
The deployed coefficients are refitted on all labelled hours with the same settings.

Lead times (assumption, not checked against run publication times): day 0 is the newest run
for each hour, about 0-3 h ahead; day 1 about 24-27 h; day 2 about 48-51 h.

Run on a machine that can reach previous-runs-api.open-meteo.com:
    python -m fra_forecast.snow_mos --data-dir data
"""

import argparse
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path

from . import snow_ml
from .domain import UTC, iso
from .sources import SourceClient, write_json

MODEL_VERSION = "snow-mos-v1"
ARTIFACT = snow_ml.MODEL_DIR / f"{MODEL_VERSION}.json"
EVALUATION = snow_ml.MODEL_DIR / f"{MODEL_VERSION}-evaluation.json"
URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
MODEL = "icon_seamless"
DAYS = (0, 1, 2)
BASE_VARS = ("temperature_2m", "dew_point_2m", "precipitation", "snowfall")
PROFILE_VAR = "temperature_850hPa"
SHORT = {"temperature_2m": "t", "dew_point_2m": "td", "precipitation": "p", "snowfall": "snow", PROFILE_VAR: "t850"}
START = date(2024, 2, 1)
TRAIN_LAST_WINTER = 2024      # winters 2023/24 (from March 2024) and 2024/25
TEST_WINTER = 2025            # 2025/26
FEATURES = ["pp_logit", "pp_logit_x_wet", "log_p", "log_p_window", "wet", "icon_snow", "warm_layer", "t850_missing", "lead_days"]
C = 1.0


def var_name(var, day):
    return var if day == 0 else f"{var}_previous_day{day}"


def months(start, end):
    first = date(start.year, start.month, 1)
    while first <= end:
        nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
        yield first, min(end, nxt - timedelta(days=1))
        first = nxt


def parse_block(data, variables, into):
    """Merge one Previous Runs response into {stamp: {day: {short: value}}}."""
    hourly = data.get("hourly") or {}
    for i, t in enumerate(hourly.get("time", [])):
        stamp = t[:13].replace("-", "").replace("T", "")
        for var in variables:
            for day in DAYS:
                values = hourly.get(var_name(var, day))
                if values is not None and i < len(values) and values[i] is not None:
                    into.setdefault(stamp, {}).setdefault(day, {})[SHORT[var]] = values[i]
    return into


def fetch(client, end, progress=print):
    """Archived icon_seamless forecasts by month. Completed months are cached as immutable."""
    out, notes = {}, []
    for first, last in months(START, end):
        for variables in (BASE_VARS, (PROFILE_VAR,)):
            hourly = ",".join(var_name(v, d) for v in variables for d in DAYS)
            url = (f"{URL}?latitude={snow_ml.LAT}&longitude={snow_ml.LON}&hourly={hourly}&models={MODEL}"
                   f"&start_date={first}&end_date={last}&timezone=UTC")
            try:
                data, _ = client.json("previous_runs_icon_seamless", url, immutable=last < end - timedelta(days=3))
                parse_block(data, variables, out)
            except Exception as exc:  # a missing month or an unsupported variable is skipped, never filled
                notes.append(f"{first:%Y-%m} {variables[0]}: {exc}")
        progress(f"Previous Runs {first:%Y-%m}: {len(out)} hours so far", flush=True)
    return out, notes


def features(pp_artifact, row, window, lead_days):
    """MOS features for one forecast value. row: t, td, p, snow, optional t850 (all forecast)."""
    t, td, p = row["t"], min(row["td"], row["t"]), max(0.0, row["p"])
    q = min(1 - 1e-4, max(1e-4, snow_ml.p_type(pp_artifact, t, td, p, 0.0)))
    logit = math.log(q / (1 - q))
    wet = float(p >= 0.1)
    t850 = row.get("t850")
    warm = float(t850 is not None and t850 > 0.5 and t <= 0.5)
    return [logit, logit * wet, math.log1p(p), math.log1p(max(p, window or 0.0)), wet,
            float((row.get("snow") or 0) > 0), warm, float(t850 is None), lead_days]


def window_max(forecasts, stamp, day):
    at = datetime.strptime(stamp, "%Y%m%d%H")
    values = []
    for k in (-1, 0, 1):
        f = forecasts.get((at + timedelta(hours=k)).strftime("%Y%m%d%H"), {}).get(day, {})
        if f.get("p") is not None:
            values.append(f["p"])
    return max(values) if values else None


def dataset(forecasts, hours, pp_artifact):
    rows = []
    for stamp, by_day in forecasts.items():
        if int(stamp[4:6]) not in snow_ml.COLD_MONTHS:
            continue
        obs = hours.get(stamp)
        if not obs:
            continue
        _, winter = snow_ml.labelled(obs)
        if winter is None:
            continue
        for day, row in by_day.items():
            if any(row.get(k) is None for k in ("t", "td", "p")):
                continue
            rows.append({"stamp": stamp, "day": day, "winter": snow_ml.winter_of(stamp), "y": int(winter), "row": row,
                         "x": features(pp_artifact, row, window_max(forecasts, stamp, day), float(day))})
    return rows


def predict(artifact, pp_artifact, row, window, lead_hours):
    if artifact is None or pp_artifact is None or any(row.get(k) is None for k in ("t", "td", "p")):
        return None
    lead_days = min(2.0, max(0.0, lead_hours / 24))
    return round(snow_ml._logit(artifact["model"], features(pp_artifact, row, window, lead_days)), 4)


def load_artifact(path=ARTIFACT):
    try:
        artifact = json.loads(Path(path).read_text())
        return artifact if artifact.get("model_version") == MODEL_VERSION else None
    except (OSError, ValueError):
        return None


def predict_hours(rows, now, artifact=None, pp_artifact=None):
    """MOS probabilities for winter.json hours (rows with temperature_c, dew_point_c, precipitation_mm, snowfall_cm, t850_c)."""
    from .domain import parse_time
    artifact = artifact if artifact is not None else load_artifact()
    pp_artifact = pp_artifact if pp_artifact is not None else snow_ml.load_artifact()
    out = []
    for i, r in enumerate(rows):
        lead = max(0.0, (parse_time(r["valid_time"]) - now).total_seconds() / 3600)
        window = max([rows[j].get("precipitation_mm") or 0 for j in (i - 1, i, i + 1) if 0 <= j < len(rows)])
        row = {"t": r.get("temperature_c"), "td": r.get("dew_point_c"), "p": r.get("precipitation_mm"),
               "snow": r.get("snowfall_cm"), "t850": r.get("t850_c")}
        out.append(predict(artifact, pp_artifact, row, window, lead))
    return out


def baselines(r, pp_artifact, clim):
    from .winter import precip_type
    row = r["row"]
    td = min(row["td"], row["t"])
    rule_row = {"precipitation_mm": row["p"], "temperature_c": row["t"], "dew_point_c": row["td"],
                "wet_bulb_c": snow_ml.wet_bulb(row["t"], td), "snowfall_cm": row.get("snow"), "t850_c": row.get("t850")}
    pp = snow_ml.predict(pp_artifact, row["t"], row["td"], row["p"], row["p"], r["day"] * 24 + 1)
    return {"climatology": clim.get(int(r["stamp"][4:6]), 0.0),
            "rule": float(precip_type(rule_row) in ("snow", "mixed", "freezing")),
            "icon_snowfall": float((row.get("snow") or 0) > 0 and row["p"] >= 0.1),
            "snow_pp_v1": pp["p_winter_precip"] if pp else None}


def evaluate_block(rows, model, pp_artifact, clim):
    out = {}
    for day in DAYS:
        at = [r for r in rows if r["day"] == day]
        if not at:
            out[str(day)] = {"n": 0}
            continue
        ys = [r["y"] for r in at]
        preds = {"mos": [snow_ml._logit(model, r["x"]) for r in at]}
        base = [baselines(r, pp_artifact, clim) for r in at]
        for name in ("climatology", "rule", "icon_snowfall", "snow_pp_v1"):
            preds[name] = [b[name] for b in base]
        ref = snow_ml.scores(list(zip(preds["climatology"], ys)))
        block = {"climatology": ref}
        for name in ("rule", "icon_snowfall", "snow_pp_v1", "mos"):
            pairs = [(p, y) for p, y in zip(preds[name], ys) if p is not None]
            block[name] = snow_ml.with_skill(snow_ml.scores(pairs), ref["brier"])
        block["reliability_mos"] = snow_ml.reliability(list(zip(preds["mos"], ys)))
        out[str(day)] = block
    return out


def build(data_dir, now=None, progress=print):
    now = now or datetime.now(UTC)
    pp_artifact = snow_ml.load_artifact()
    if pp_artifact is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    hours, sources = snow_ml.station_hours(client)
    last_obs = max(k for k, h in hours.items() if snow_ml.labelled(h)[1] is not None)
    end = datetime.strptime(last_obs, "%Y%m%d%H").date()
    forecasts, notes = fetch(client, end, progress)
    rows = dataset(forecasts, hours, pp_artifact)
    train = [r for r in rows if r["winter"] <= TRAIN_LAST_WINTER]
    test = [r for r in rows if r["winter"] == TEST_WINTER]
    later = [r for r in rows if r["winter"] > TEST_WINTER]
    if len(train) < 500 or sum(r["y"] for r in train) < 20:
        raise SystemExit(f"Too little training data: {len(train)} rows, {sum(r['y'] for r in train)} events. Notes: {notes[:5]}")
    held_out = snow_ml._fit_logistic([r["x"] for r in train], [r["y"] for r in train], C)
    clim = snow_ml.monthly_climatology(hours)
    count = lambda rs: {"rows": len(rs), "event_rows": sum(r["y"] for r in rs),
                        "event_hours": len({r["stamp"] for r in rs if r["y"]})}
    evaluation = {
        "model_version": MODEL_VERSION, "generated_at": iso(now),
        "inputs": f"Open-Meteo Previous Runs API, {MODEL}: newest run (day 0) and runs 1 and 2 days earlier",
        "lead_assumption": "day 0 ≈ 0-3 h, day 1 ≈ 24-27 h, day 2 ≈ 48-51 h ahead; publication delay not checked",
        "label": "winter precipitation at DWD 01420 in the hour ending at the valid time (weather event, not a service order)",
        "split": {"train": "winters 2023/24 (from March 2024) and 2024/25", "test": "winter 2025/26, October-April",
                  "later": "2026/27 so far", "months": "October-April",
                  "counts": {"train": count(train), "test": count(test), "later": count(later)}},
        "climatology": "monthly event rate, winters 2000/01-2020/21 (DWD 01420)",
        "test": evaluate_block(test, held_out, pp_artifact, clim),
        "later": evaluate_block(later, held_out, pp_artifact, clim) if later else {},
        "fetch_notes": notes[:20],
    }
    deployed = snow_ml._fit_logistic([r["x"] for r in train + test + later], [r["y"] for r in train + test + later], C)
    deployed["features"] = FEATURES
    held_out["features"] = FEATURES
    artifact = {
        "model_version": MODEL_VERSION, "created_at": iso(now), "status": "provisional",
        "target": "winter precipitation (snow, sleet, graupel, ice pellets, freezing drizzle/rain) at DWD 01420 in the hour ending at the valid time",
        "target_kind": "observed_weather_event_not_service_order",
        "formula": "logistic regression on ICON forecast features, incl. the snow-pp-v1 type logit; trained on archived forecasts 0-2 days ahead",
        "model": deployed, "held_out_model": held_out, "fit": "deployed model refitted on all labelled hours; scores come from held_out_model",
        "depends_on": snow_ml.MODEL_VERSION,
        "sources": sources + [{"url": URL, "model": MODEL, "from": str(START), "to": str(end)}],
    }
    write_json(ARTIFACT, artifact)
    write_json(EVALUATION, evaluation)
    return artifact, evaluation


def summary(evaluation):
    lines = [f"{MODEL_VERSION}: {json.dumps(evaluation['split']['counts'])}"]
    for part in ("test", "later"):
        for day, block in evaluation.get(part, {}).items():
            if not block.get("climatology"):
                continue
            lines.append(f"{part} day {day}: events {block['climatology']['events']} of {block['climatology']['n']}")
            for name in ("climatology", "rule", "icon_snowfall", "snow_pp_v1", "mos"):
                s = block.get(name, {})
                lines.append(f"  {name:14} brier {s.get('brier')}  bss {s.get('bss', '-')}  pod {s.get('pod')}  far {s.get('far')}  csi {s.get('csi')}")
    if evaluation.get("fetch_notes"):
        lines.append(f"notes: {evaluation['fetch_notes'][:3]}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    _, evaluation = build(args.data_dir)
    print(summary(evaluation))


if __name__ == "__main__":
    main()
