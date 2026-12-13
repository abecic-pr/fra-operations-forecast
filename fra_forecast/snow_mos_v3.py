"""snow-mos-v3: the 6-hour snow model with more ICON fields and GFS/ECMWF as inputs.

Chosen from the training experiments on 12 Dec 2026 (fra_forecast/snow_mos_exp.py, variant "both"):
it beat snow-mos-v2 at FRA on Brier skill and best-threshold CSI at every lead (leave one winter out).

Inputs per 6-h block, on top of snow-mos-v2's ICON features:
- ICON weather code: share of hours with snow, freezing and liquid codes; ICON mean cloud cover.
- GFS (gfs_seamless) and ECMWF IFS (ecmwf_ifs025) at the same point: snowfall yes/no, log precipitation
  sum and minimum 2 m temperature, each with an availability flag, plus the share of models with snow.
ECMWF's archive has the newest run only, so the model learned ECMWF at the shortest lead only.
Live, ECMWF is therefore used only for windows starting within ECMWF_MAX_LEAD_H; later windows get
the ECMWF flag 0, exactly as in training. Missing inputs are 0 with flag 0, never filled in.

    python -m fra_forecast.snow_mos_v3 --data-dir data
"""

import argparse
from datetime import datetime
import json
from pathlib import Path

from . import snow_ml, snow_mos
from . import snow_mos_exp as exp
from .domain import UTC, iso, parse_time
from .sources import SourceClient, write_json

MODEL_VERSION = "snow-mos-v3"
ARTIFACT = snow_ml.MODEL_DIR / f"{MODEL_VERSION}.json"
EVALUATION = snow_ml.MODEL_DIR / f"{MODEL_VERSION}-evaluation.json"
BLOCKS = snow_ml.MODEL_DIR / f"{MODEL_VERSION}-blocks.json"
ICON_FIELDS = ("weather_code", "cloud_cover")          # the extra ICON fields the archive serves (probed 12 Dec 2026)
ICON_KEEP = ["wc_snow_fraction", "wc_freezing_fraction", "wc_liquid_fraction", "wc_available",
             "cloud_cover_mean", "cloud_cover_available"]
FEATURES = snow_mos.FEATURES + ICON_KEEP + exp.MODEL_FEATURES
ECMWF_MAX_LEAD_H = 12
LIVE_MODELS = {"gfs": "gfs_seamless", "ecmwf": "ecmwf_ifs025"}


def vector(x):
    """Feature vector in FEATURES order from the experiment's feature groups."""
    icon = dict(zip(exp.ICON_FEATURES, x["icon"]))
    return x["base"] + [icon[n] for n in ICON_KEEP] + x["models"]


def cross_validate(rows, clim, vec=None):
    vec = vec or vector
    items, preds, folds = [], [], {}
    for winter in snow_mos.FOLDS:
        test = [r for r in rows if r["station"] == snow_mos.FRA and r["winter"] == winter
                and r["start"] >= "2026101500" * (winter == 2026)]
        train = [r for r in rows if r["winter"] != winter]
        if not test or sum(r["y"] for r in train) < 30:
            continue
        model = snow_ml._fit_logistic([vec(r["x"]) for r in train], [r["y"] for r in train], snow_mos.C)
        p = [snow_ml._logit(model, vec(r["x"])) for r in test]
        folds[str(winter)] = {"winter": f"{winter}/{str(winter + 1)[2:]}", "train_rows": len(train),
                              "train_events": sum(r["y"] for r in train), "scores": snow_mos.score_table(test, p, clim)}
        items += test
        preds += p
    return items, preds, folds


def build(data_dir, now=None, progress=print):
    now = now or datetime.now(UTC)
    pp = snow_ml.load_artifact()
    if pp is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    rows, clim, stations, notes = exp.collect(client, pp, ICON_FIELDS, comparators=("meteofrance_seamless",), progress=progress)
    items, preds, folds = cross_validate(rows, clim)
    if not items:
        raise SystemExit(f"No FRA test blocks. Notes: {notes[:5]}")
    pooled = snow_mos.score_table(items, preds, clim)
    model = snow_ml._fit_logistic([vector(r["x"]) for r in rows], [r["y"] for r in rows], snow_mos.C)
    model["features"] = FEATURES
    best = {day: block["best_threshold_mos"] for day, block in pooled.items()}
    sources = [{"url": snow_mos.URL, "model": snow_mos.MODEL, "from": str(snow_mos.START), "fields": list(snow_mos.BASE_VARS + ICON_FIELDS)}] + \
              [{"url": snow_mos.URL, "model": m, "from": str(first), "fields": list(exp.MODEL_VARS)} for m, _, first in exp.MODELS] + \
              [{"dwd": snow_ml.DWD, "products": list(snow_ml.PRODUCTS), "stations": [s["id"] for s in stations]}]
    evaluation = {
        "model_version": MODEL_VERSION, "generated_at": iso(now),
        "target": "winter precipitation reported in any hour of a 6-h block (00-06, 06-12, 12-18, 18-24 UTC) at the station",
        "target_kind": "observed_weather_event_not_service_order",
        "inputs": "Open-Meteo Previous Runs API: icon_seamless (incl. weather code and cloud cover), gfs_seamless and "
                  "ecmwf_ifs025 (newest run only), newest run (day 0) and runs 1 and 2 days earlier, at each station",
        "lead_assumption": "day 0 ≈ 0-3 h, day 1 ≈ 24-27 h, day 2 ≈ 48-51 h ahead; publication delay not checked; "
                           f"ECMWF used only for windows starting within {ECMWF_MAX_LEAD_H} h",
        "method": "Leave one winter out: each FRA winter is predicted by a model fitted on all other winters at all stations.",
        "climatology": "monthly rate of 6-h blocks with winter precipitation at FRA, winters 2000/01-2020/21",
        "stations": stations, "training_blocks": len(rows), "training_event_blocks": sum(r["y"] for r in rows),
        "fra_pooled": pooled, "folds": folds, "best_threshold_mos": best, "notes": notes[:30],
        "comparators": [{"model": m, "label": label, "variables": list(snow_mos.COMPARATOR_VARS), "url": snow_mos.URL,
                         "rule": "yes if snowfall > 0 and precipitation >= 0.1 mm in any hour of the block",
                         "also_an_input": m != "meteofrance_seamless"} for m, label in snow_mos.COMPARATORS],
        "calibrated_note": "yes/no models turned into probabilities by the leave-one-winter-out event rate after 'yes' and after 'no' at FRA",
        "selection_note": "chosen as the best of six variants on these test winters (snow_mos_exp round 1); expect a slightly smaller gain on new winters",
    }
    artifact = {
        "model_version": MODEL_VERSION, "created_at": iso(now), "status": "provisional",
        "target": "winter precipitation (snow, sleet, graupel, ice pellets, freezing drizzle/rain) in the next 6 hours at the station",
        "target_kind": "observed_weather_event_not_service_order",
        "formula": "logistic regression on 6-h block features of the ICON forecast (incl. snow-pp-v1 probabilities, weather code, "
                   "cloud cover) and of GFS and ECMWF; trained on archived forecasts 0-2 days ahead at 25 DWD stations",
        "model": model, "best_threshold": best, "block_hours": snow_mos.BLOCK, "depends_on": snow_ml.MODEL_VERSION,
        "ecmwf_max_lead_hours": ECMWF_MAX_LEAD_H, "live_models": LIVE_MODELS,
        "fit": "fitted on all blocks of all stations; scores come from leave-one-winter-out models",
        "sources": sources,
    }
    write_json(ARTIFACT, artifact)
    write_json(EVALUATION, evaluation)
    table = snow_mos.block_table(items, preds)
    table["model_version"] = MODEL_VERSION
    write_json(BLOCKS, table)
    return artifact, evaluation


# --- Live ---------------------------------------------------------------------------------------
def load_artifact(path=ARTIFACT):
    try:
        artifact = json.loads(Path(path).read_text())
        return artifact if artifact.get("model_version") == MODEL_VERSION else None
    except (OSError, ValueError):
        return None


def live_features(pp, window, others, lead_hours):
    """window: winter.json hour rows; others: {"gfs"|"ecmwf": {valid_time: {"t", "p", "snow"}}}."""
    icon_rows = [{"t": w.get("temperature_c"), "td": w.get("dew_point_c"), "p": w.get("precipitation_mm"),
                  "snow": w.get("snowfall_cm"), "wc": w.get("weather_code"), "cc": w.get("cloud_cover_pct")} for w in window]
    base = snow_mos.block_features(pp, icon_rows, lead_hours)
    if base is None:
        return None
    stamps = [w["valid_time"] for w in window]
    summaries = {}
    for tag in ("gfs", "ecmwf"):
        if tag == "ecmwf" and lead_hours - 3 > ECMWF_MAX_LEAD_H:
            summaries[tag] = None
            continue
        series = (others or {}).get(tag) or {}
        summaries[tag] = exp.model_block([series.get(s) for s in stamps])
    icon_yes = float(any((r.get("snow") or 0) > 0 and (r.get("p") or 0) >= 0.1 for r in icon_rows if r.get("p") is not None))
    x = {"base": base, "icon": exp.icon_features(icon_rows), "models": exp.model_features(summaries, icon_yes)}
    return vector(x)


def predict_windows(rows, now, artifact, pp, others=None):
    """P(winter precipitation in the 6 h starting at each hour) for winter.json rows; None near the end or without inputs."""
    out = []
    for i, r in enumerate(rows):
        window = rows[i:i + snow_mos.BLOCK]
        if artifact is None or pp is None or len(window) < snow_mos.MIN_HOURS:
            out.append(None)
            continue
        lead = max(0.0, (parse_time(r["valid_time"]) - now).total_seconds() / 3600)
        x = live_features(pp, window, others, lead + 3)
        out.append(None if x is None else round(snow_ml._logit(artifact["model"], x), 4))
    return out


def parse_other_models(data):
    """Open-Meteo multi-model response -> {"gfs"|"ecmwf": {valid_time: {"t", "p", "snow"}}}; unit-checked."""
    hourly, units = data.get("hourly") or {}, data.get("hourly_units") or {}
    out = {}
    for tag, model in LIVE_MODELS.items():
        names = {"t": f"temperature_2m_{model}", "p": f"precipitation_{model}", "snow": f"snowfall_{model}"}
        expected = {"t": "°C", "p": "mm", "snow": "cm"}
        if any(n in units and units[n] != expected[k] for k, n in names.items()):
            raise ValueError(f"Unexpected units for {model}")
        series = {}
        for i, stamp in enumerate(hourly.get("time", [])):
            row = {k: (hourly.get(n) or [None] * (i + 1))[i] if i < len(hourly.get(n) or []) else None for k, n in names.items()}
            if all(v is not None for v in row.values()):
                series[iso(parse_time(stamp if stamp.endswith("Z") else stamp + "Z"))] = row
        out[tag] = series
    return out


def other_models(client, lat, lon):
    from urllib.parse import urlencode
    params = {"latitude": lat, "longitude": lon, "hourly": ",".join(exp.MODEL_VARS), "models": ",".join(LIVE_MODELS.values()),
              "forecast_hours": 56, "timezone": "UTC"}
    data, meta = client.json("forecast_other_models", "https://api.open-meteo.com/v1/forecast?" + urlencode(params))
    parsed = parse_other_models(data)
    return {**parsed, "fetched_at": meta.get("fetched_at")}


def summary(evaluation):
    return snow_mos.summary(evaluation).replace(snow_mos.MODEL_VERSION, MODEL_VERSION)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    _, evaluation = build(args.data_dir)
    print(summary(evaluation))


if __name__ == "__main__":
    main()
