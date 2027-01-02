"""Train and test the 6-hour snow model at the leads that matter for ordering: about 4, 10 and 16 h ahead.

snow-mos-v3 learned from the Previous Runs archive, which only has the newest run (≈0-3 h) and the
runs 1 and 2 days earlier (≈24 h, ≈48 h). The winter service is ordered about 8 h ahead. This module
adds training rows from single archived ICON runs (Open-Meteo Single Runs API):

- For every ICON run at 00, 06, 12 and 18 UTC in the cold months, the forecast is "issued" when the
  run is available (run time + ICON_DELAY_H). The 6-h blocks starting 6, 12 and 18 h after the run
  then start about 4, 10 and 16 h after issue.
- GFS and ECMWF, if the archive has their single runs, come from the latest run that was available
  at the issue time (run time + their own delay), never a later one. ECMWF is used only for blocks
  starting within snow_mos_v3.ECMWF_MAX_LEAD_H, exactly as live.
- Features are snow-mos-v3's (same code path), so a model trained here can replace v3 live unchanged.

Test, leave one winter out at FRA (DWD 01420, observed weather):
  v3        snow-mos-v3's training rows only (what runs live today), scored at the new leads
  v3_lead   the same plus the single-run rows of the other winters
Both are scored on exactly the same FRA blocks, next to ICON snowfall yes/no and the rule baseline.
Nothing changes the live model. Run data/archive-probe.json first (python -m fra_forecast.archive_probe):
it sets the ICON model, the first day and which GFS/ECMWF single runs exist.

    python -m fra_forecast.snow_mos_lead --data-dir data [--stations 10]
"""

import argparse
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import urlencode

from . import snow_ml, snow_mos, snow_mos_v3 as v3
from . import snow_mos_exp as exp
from .domain import UTC, iso
from .sources import SourceClient, write_json

URL = "https://single-runs-api.open-meteo.com/v1/forecast"
EVALUATION = snow_ml.MODEL_DIR / "snow-mos-lead-evaluation.json"
BLOCKS = snow_ml.MODEL_DIR / "snow-mos-lead-blocks.json"
RUN_HOURS = (0, 6, 12, 18)
OFFSETS = (6, 12, 18)                 # block start after the ICON run start
# Hours from run start until a run is assumed usable. Conservative; publication times are not logged.
DELAY_H = {"icon_d2": 2, "icon_eu": 3, "gfs": 5, "ecmwf": 7}
ICON_VARS = snow_mos.BASE_VARS + v3.ICON_FIELDS
FORECAST_HOURS = {"icon": max(OFFSETS) + snow_mos.BLOCK, "other": max(OFFSETS) + snow_mos.BLOCK + 12}


class RateLimited(SystemExit):
    pass


def nearest_stations(n=None):
    fra = snow_mos.STATIONS[0]
    dist = lambda s: math.hypot(s[2] - fra[2], (s[3] - fra[3]) * math.cos(math.radians(fra[2])))
    ordered = sorted(snow_mos.STATIONS, key=dist)
    return ordered[:n] if n else ordered


# --- Fetch -------------------------------------------------------------------------------------
def stamp_of(text):
    return text[:13].replace("-", "").replace("T", "")


def parse_locations(data, variables):
    """Single Runs response (a dict for one location, a list for several) -> [{stamp: {short: value}}]."""
    out = []
    for loc in data if isinstance(data, list) else [data]:
        hourly, series = loc.get("hourly") or {}, {}
        for i, t in enumerate(hourly.get("time", [])):
            row = {snow_mos.SHORT[v]: hourly[v][i] for v in variables if hourly.get(v) is not None and i < len(hourly[v]) and hourly[v][i] is not None}
            if row:
                series[stamp_of(t)] = row
        out.append(series)
    return out


def run_url(model, run, stations, variables, hours):
    params = {"latitude": ",".join(str(s[2]) for s in stations), "longitude": ",".join(str(s[3]) for s in stations),
              "models": model, "run": run.strftime("%Y-%m-%dT%H:%M"), "forecast_hours": hours,
              "hourly": ",".join(variables), "timezone": "UTC"}
    return URL + "?" + urlencode(params)


def fetch_run(client, model, run, stations, variables, hours, notes):
    """One archived run for all stations, cached as immutable. None if the archive lacks it."""
    for attempt in range(6):
        try:
            data, _ = client.json(f"single_runs_{model}", run_url(model, run, stations, variables, hours), immutable=True)
            locations = parse_locations(data, variables)
            return {s[0]: loc for s, loc in zip(stations, locations)} if len(locations) == len(stations) else None
        except HTTPError as exc:
            if exc.code in (400, 404):
                notes.append(f"{model} {run:%Y-%m-%d %H}Z: not in archive")
                return None
            if exc.code != 429:
                notes.append(f"{model} {run:%Y-%m-%d %H}Z: {exc}")
                return None
            if attempt == 5:
                raise RateLimited("Open-Meteo rate limit reached. Runs loaded so far are cached: start the same command "
                                  "again later (the daily limit resets at midnight UTC).")
            time.sleep(90)
        except (OSError, ValueError) as exc:
            notes.append(f"{model} {run:%Y-%m-%d %H}Z: {exc}")
            return None
    return None


def latest_run(issue, delay, step=6):
    """Start of the newest run of a model (runs every `step` h) that is usable at `issue`."""
    usable = issue - timedelta(hours=delay)
    return usable.replace(hour=usable.hour - usable.hour % step, minute=0, second=0, microsecond=0)


def runs_between(first, last):
    day = first
    while day <= last:
        for h in RUN_HOURS:
            run = datetime(day.year, day.month, day.day, h, tzinfo=UTC)
            # the blocks of this run must fall into the cold months
            if (run + timedelta(hours=min(OFFSETS))).month in snow_ml.COLD_MONTHS:
                yield run
        day += timedelta(days=1)


# --- Rows --------------------------------------------------------------------------------------
def lead_rows(station, hours, pp, run, icon_model, icon, others):
    """Rows for one station and one ICON run. icon: {stamp: row}; others: {"gfs"|"ecmwf": {stamp: row} or None}."""
    issue = run + timedelta(hours=DELAY_H[icon_model])
    out = []
    for offset in OFFSETS:
        start_dt = run + timedelta(hours=offset)
        start = start_dt.strftime("%Y%m%d%H")
        if start_dt.month not in snow_ml.COLD_MONTHS:
            continue
        y = snow_mos.block_label(hours, start)
        if y is None:
            continue
        stamps = snow_mos.block_stamps(start)
        rows = [icon.get(s) for s in stamps]
        lead_h = (start_dt - issue).total_seconds() / 3600
        base = snow_mos.block_features(pp, rows, lead_h + 3)
        if base is None:
            continue
        summaries = {}
        for tag in ("gfs", "ecmwf"):
            series = (others or {}).get(tag)
            use = series is not None and (tag != "ecmwf" or lead_h <= v3.ECMWF_MAX_LEAD_H)
            summaries[tag] = exp.model_block([series.get(s) for s in stamps]) if use else None
        icon_yes = float(any(r and (r.get("snow") or 0) > 0 and (r.get("p") or 0) >= 0.1 for r in rows))
        x = {"base": base, "icon": exp.icon_features(rows), "models": exp.model_features(summaries, icon_yes)}
        item = {"station": station, "start": start, "winter": snow_ml.winter_of(start), "lead": offset, "lead_h": lead_h,
                "y": y, "v": v3.vector(x)}
        if station == snow_mos.FRA:
            item["base"] = snow_mos.baselines(pp, rows, lead_h + 3)
        out.append(item)
    return out


def collect_lead(client, pp, stations, icon_model, first, last, gfs_model=None, ecmwf_model=None, hours_by_station=None, progress=print):
    rows, notes = [], []
    runs = list(runs_between(first, last))
    other_models = {t: m for t, m in (("gfs", gfs_model), ("ecmwf", ecmwf_model)) if m}
    progress(f"{len(runs)} ICON runs ({icon_model}) for {len(stations)} stations, plus {', '.join(other_models.values()) or 'no other models'}", flush=True)
    for k, run in enumerate(runs):
        icon = fetch_run(client, icon_model, run, stations, ICON_VARS, FORECAST_HOURS["icon"], notes)
        if icon is None:
            continue
        issue = run + timedelta(hours=DELAY_H[icon_model])
        others = {}
        for tag, model in other_models.items():
            # The newest usable run; if the archive lacks it (some models run only at 00/12 UTC), the one before.
            other_run, got = latest_run(issue, DELAY_H[tag]), None
            for _ in range(2):
                got = fetch_run(client, model, other_run, stations, exp.MODEL_VARS, FORECAST_HOURS["other"], notes)
                if got is not None:
                    break
                other_run -= timedelta(hours=6)
            others[tag] = got
        for sid, *_ in stations:
            rows += lead_rows(sid, hours_by_station[sid], pp, run, icon_model, icon.get(sid, {}),
                              {t: (o or {}).get(sid) if o else None for t, o in others.items()})
        if k % 100 == 0:
            progress(f"  {run:%Y-%m-%d %H}Z · {len(rows)} rows so far", flush=True)
    return rows, notes


# --- Evaluation --------------------------------------------------------------------------------
def skill(result, ref):
    """Brier skill against the climatology; None without events, where a skill score says nothing."""
    result = snow_ml.with_skill(result, ref["brier"])
    if not ref.get("events"):
        result["bss"] = None
    return result


def score(items, preds, clim):
    """Per lead: Brier skill against the monthly climatology, threshold table, best CSI, reliability."""
    out = {}
    for lead in sorted({r["lead"] for r in items}):
        idx = [i for i, r in enumerate(items) if r["lead"] == lead]
        ref = snow_ml.scores([(clim.get(int(items[i]["start"][4:6]), 0.0), items[i]["y"]) for i in idx])
        block = {"n": len(idx), "events": ref["events"], "lead_hours_after_issue": round(sum(items[i]["lead_h"] for i in idx) / len(idx), 1),
                 "climatology": ref}
        for name, values in preds.items():
            pairs = [(values[i], items[i]["y"]) for i in idx]
            table = snow_mos.thresholds(pairs)
            block[name] = {**skill(snow_ml.scores(pairs), ref),
                           "best_threshold": max(table, key=lambda r: r["csi"] or 0), "thresholds": table,
                           "reliability": snow_ml.reliability(pairs)}
        for name in ("icon_snowfall", "rule"):
            ys = [items[i]["y"] for i in idx]
            cal = snow_mos.calibrated([(items[i]["base"][name], items[i]["y"], items[i]["winter"]) for i in idx])
            yes_no = snow_ml.scores([(items[i]["base"][name], items[i]["y"]) for i in idx])
            block[name] = {"yes_no": yes_no, "calibrated": skill(snow_ml.scores(list(zip(cal, ys))), ref)}
        out[str(lead)] = block
    return out


def evaluate(prev_rows, lead_rows_, clim):
    """Leave one winter out at FRA: v3 (previous-runs rows only) and v3_lead (plus single-run rows)."""
    prev = [{"v": v3.vector(r["x"]), **{k: r[k] for k in ("station", "start", "winter", "y")}, "day": r["day"]} for r in prev_rows]
    items, preds, folds, check = [], {"v3": [], "v3_lead": []}, {}, {"v3": [], "v3_lead": [], "items": []}
    for winter in sorted({r["winter"] for r in lead_rows_ if r["station"] == snow_mos.FRA}):
        test = [r for r in lead_rows_ if r["station"] == snow_mos.FRA and r["winter"] == winter
                and r["start"] >= "2026101500" * (winter == 2026)]
        train_prev = [r for r in prev if r["winter"] != winter]
        train_lead = [r for r in lead_rows_ if r["winter"] != winter]
        if not test or sum(r["y"] for r in train_prev) < 30:
            continue
        a = snow_ml._fit_logistic([r["v"] for r in train_prev], [r["y"] for r in train_prev], snow_mos.C)
        both = train_prev + train_lead
        b = snow_ml._fit_logistic([r["v"] for r in both], [r["y"] for r in both], snow_mos.C)
        pa = [snow_ml._logit(a, r["v"]) for r in test]
        pb = [snow_ml._logit(b, r["v"]) for r in test]
        folds[str(winter)] = {"winter": f"{winter}/{str(winter + 1)[2:]}", "test_blocks": len(test), "events": sum(r["y"] for r in test),
                              "train_rows_v3": len(train_prev), "train_rows_v3_lead": len(both),
                              "scores": score(test, {"v3": pa, "v3_lead": pb}, clim)}
        items += test
        preds["v3"] += pa
        preds["v3_lead"] += pb
        # Does adding the single-run rows hurt v3 at its own leads (0-3 h, 24 h, 48 h)?
        own = [r for r in prev if r["station"] == snow_mos.FRA and r["winter"] == winter and r["start"] >= "2026101500" * (winter == 2026)]
        check["items"] += own
        check["v3"] += [snow_ml._logit(a, r["v"]) for r in own]
        check["v3_lead"] += [snow_ml._logit(b, r["v"]) for r in own]
    own_leads = {}
    for day in snow_mos.DAYS:
        idx = [i for i, r in enumerate(check["items"]) if r["day"] == day]
        if not idx:
            continue
        ref = snow_ml.scores([(clim.get(int(check["items"][i]["start"][4:6]), 0.0), check["items"][i]["y"]) for i in idx])
        own_leads[str(day)] = {m: skill(snow_ml.scores([(check[m][i], check["items"][i]["y"]) for i in idx]), ref)["bss"]
                               for m in ("v3", "v3_lead")}
    return items, preds, folds, own_leads


def probe_defaults(data_dir):
    """ICON model, first day and GFS/ECMWF single-run models from data/archive-probe.json, if it exists."""
    path = Path(data_dir) / "archive-probe.json"
    if not path.exists():
        return {}
    single = json.loads(path.read_text()).get("archives", {}).get("single", {})
    icon = [m for m in ("icon_d2", "icon_eu") if (single.get(m) or {}).get("first_day")]
    if not icon:
        return {}
    model = min(icon, key=lambda m: single[m]["first_day"])
    return {"icon_model": model, "start": single[model]["first_day"],
            "gfs_model": "gfs_global" if (single.get("gfs_global") or {}).get("first_day") else None,
            "ecmwf_model": "ecmwf_ifs025" if (single.get("ecmwf_ifs025") or {}).get("first_day") else None}


def build(data_dir, icon_model="icon_d2", start=None, gfs_model=None, ecmwf_model=None, n_stations=None, now=None, progress=print):
    now = now or datetime.now(UTC)
    pp = snow_ml.load_artifact()
    if pp is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    stations = nearest_stations(n_stations)
    hours, last = {}, None
    for sid, *_ in stations:
        hours[sid] = snow_ml.station_hours(client, sid, **({} if sid == snow_mos.FRA else {"since": "2024010100"}))[0]
        labelled = [k for k, h in hours[sid].items() if k >= "2024010100" and snow_ml.labelled(h)[1] is not None]
        if labelled:
            end = datetime.strptime(max(labelled), "%Y%m%d%H").date()
            last = end if last is None else max(last, end)
    first = date.fromisoformat(start) if start else snow_mos.START
    lead, notes = collect_lead(client, pp, stations, icon_model, first, last, gfs_model, ecmwf_model, hours, progress)
    progress(f"single-run rows: {len(lead)} ({sum(r['y'] for r in lead)} with winter precipitation); loading snow-mos-v3's rows …", flush=True)
    prev, clim, _, prev_notes = exp.collect(client, pp, v3.ICON_FIELDS, progress=lambda *a, **k: None)
    items, preds, folds, own = evaluate(prev, lead, clim)
    if not items:
        raise SystemExit(f"No FRA test blocks from single runs. Notes: {notes[:5]}")
    evaluation = {
        "generated_at": iso(now), "target": "winter precipitation reported in any hour of a 6-h block at FRA (weather event, not a service order)",
        "single_runs": {"url": URL, "icon_model": icon_model, "gfs_model": gfs_model, "ecmwf_model": ecmwf_model,
                        "from": str(first), "to": str(last), "run_hours_utc": list(RUN_HOURS), "block_offsets_h": list(OFFSETS),
                        "assumed_delay_h": DELAY_H, "stations": [s[0] for s in stations]},
        "method": "Leave one winter out at FRA. v3: snow-mos-v3's previous-runs rows; v3_lead: plus single-run rows of the "
                  "other winters at all stations. Both scored on the same FRA single-run blocks.",
        "training_rows": {"previous_runs": len(prev), "single_runs": len(lead), "single_run_events": sum(r["y"] for r in lead)},
        "fra_pooled": score(items, preds, clim), "folds": folds, "own_leads_bss": own, "notes": (notes + prev_notes)[:40],
    }
    write_json(EVALUATION, evaluation)
    write_json(BLOCKS, {"description": "FRA single-run test blocks with each model's leave-one-winter-out probability",
                        "columns": {"start": [r["start"] for r in items], "lead": [r["lead"] for r in items],
                                    "lead_h": [r["lead_h"] for r in items], "winter": [r["winter"] for r in items],
                                    "observed": [r["y"] for r in items], **{m: [round(p, 4) for p in v] for m, v in preds.items()},
                                    "icon_snowfall": [r["base"]["icon_snowfall"] for r in items], "rule": [r["base"]["rule"] for r in items]}})
    return evaluation


def summary(evaluation):
    s = evaluation["single_runs"]
    lines = [f"single runs {s['icon_model']} {s['from']}..{s['to']} · GFS {s['gfs_model'] or '-'} · ECMWF {s['ecmwf_model'] or '-'} · "
             f"{evaluation['training_rows']['single_runs']} rows ({evaluation['training_rows']['single_run_events']} events)",
             "lead (h after issue) | blocks events | v3: BSS CSI POD FAR      | v3_lead: BSS CSI POD FAR | ICON yes/no CSI | rule CSI"]
    for lead, b in evaluation["fra_pooled"].items():
        cell = lambda m: f"{'   n/a' if b[m]['bss'] is None else format(b[m]['bss'], '6.3f')} {b[m]['best_threshold']['csi'] or 0:.3f} {b[m]['best_threshold']['pod'] or 0:.2f} {b[m]['best_threshold']['far'] or 0:.2f} @{b[m]['best_threshold']['threshold']:.2f}"
        lines.append(f"{b['lead_hours_after_issue']:>5} h ({lead:>2} h after run) | {b['n']:5} {b['events']:4} | {cell('v3')} | {cell('v3_lead')} | "
                     f"{b['icon_snowfall']['yes_no'].get('csi') or 0:.3f} | {b['rule']['yes_no'].get('csi') or 0:.3f}")
    for winter, f in evaluation["folds"].items():
        lines.append(f"winter {f['winter']}: {f['test_blocks']} blocks, {f['events']} events · BSS v3 / v3_lead per lead: " +
                     ", ".join(f"{l}: {sc['v3']['bss']} / {sc['v3_lead']['bss']}" for l, sc in f["scores"].items()) + ("" if f["events"] else " (no events: skill undefined)"))
    lines.append("v3's own leads (0-3 h, 24 h, 48 h), BSS v3 → v3_lead: " +
                 ", ".join(f"day {d}: {v['v3']} → {v['v3_lead']}" for d, v in evaluation["own_leads_bss"].items()))
    if evaluation.get("notes"):
        lines.append(f"notes ({len(evaluation['notes'])}): {evaluation['notes'][:3]}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--stations", type=int, default=None, help="only the N stations nearest FRA (fewer requests)")
    parser.add_argument("--icon-model", default=None)
    parser.add_argument("--start", default=None, help="first run date, YYYY-MM-DD (default: from data/archive-probe.json)")
    parser.add_argument("--no-other-models", action="store_true", help="skip GFS/ECMWF single runs")
    args = parser.parse_args()
    defaults = probe_defaults(args.data_dir)
    if not defaults and not (args.icon_model and args.start):
        raise SystemExit("Run python -m fra_forecast.archive_probe --data-dir data first, or give --icon-model and --start.")
    evaluation = build(args.data_dir, icon_model=args.icon_model or defaults["icon_model"], start=args.start or defaults["start"],
                       gfs_model=None if args.no_other_models else defaults.get("gfs_model"),
                       ecmwf_model=None if args.no_other_models else defaults.get("ecmwf_model"), n_stations=args.stations)
    print(summary(evaluation))


if __name__ == "__main__":
    main()
