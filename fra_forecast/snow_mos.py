"""Forecast-trained snow model (MOS) for FRA, snow-mos-v2: winter precipitation in 6-hour blocks.

What changed against snow-mos-v1 (tested on 12 Dec 2026, no better than snow-pp-v1):
1. Target per 6-hour block (00-06, 06-12, 12-18, 18-24 UTC) instead of a single hour:
   "is winter precipitation reported in any hour of this block?" A forecast that is two
   hours early or late is no longer a miss plus a false alarm. This matches an order decision.
2. More training data: 25 DWD lowland stations (< 400 m, within 160 km of FRA) instead of
   FRA alone. Previous Runs forecasts are fetched for each station's own coordinates.
3. Leave-one-winter-out evaluation: each winter (2024/25, 2025/26, 2026/27 so far) is tested
   on FRA with a model fitted on all other winters and stations, so every FRA winter is
   scored without having been seen. Plus a threshold table: POD, FAR and CSI per threshold.

Inputs: Open-Meteo Previous Runs API, icon_seamless (the live model), newest run (day 0) and
runs 1 and 2 days earlier. The archive starts in February/March 2024 (checked on 12 Dec 2026).
Lead times are approximate: day 0 ≈ 0-3 h, day 1 ≈ 24-27 h, day 2 ≈ 48-51 h ahead.
Target: weather event at the station, not a Fraport winter-service order.

    python -m fra_forecast.snow_mos --data-dir data
"""

import argparse
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path

from . import snow_ml
from .domain import UTC, iso, parse_time
from .sources import SourceClient, write_json

MODEL_VERSION = "snow-mos-v2"
ARTIFACT = snow_ml.MODEL_DIR / f"{MODEL_VERSION}.json"
EVALUATION = snow_ml.MODEL_DIR / f"{MODEL_VERSION}-evaluation.json"
BLOCKS = snow_ml.MODEL_DIR / f"{MODEL_VERSION}-blocks.json"
URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
MODEL = "icon_seamless"
DAYS = (0, 1, 2)
BASE_VARS = ("temperature_2m", "dew_point_2m", "precipitation", "snowfall")
SHORT = {"temperature_2m": "t", "dew_point_2m": "td", "precipitation": "p", "snowfall": "snow",
         "weather_code": "wc", "freezing_level_height": "fl", "cloud_cover": "cc", "soil_temperature_0cm": "ts",
         "temperature_850hPa": "t850"}
START = date(2024, 2, 1)
BLOCK = 6
MIN_HOURS = 5          # forecast hours needed in a block
MIN_LABELLED = 4       # labelled dry hours needed to call a block "no winter precipitation"
FOLDS = (2024, 2025, 2026)
THRESHOLDS = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5)
C = 1.0
FEATURES = ["logit_pp_any", "pp_max_wet_type", "log_p_sum", "log_p_max", "wet_fraction", "icon_snow_fraction",
            "tw_min", "tw_mean", "lead_days"]

# DWD hourly stations with present weather, dew point and precipitation, active in Dec 2026,
# below 400 m and within 160 km of FRA (DWD station lists, fetched 12 Dec 2026).
STATIONS = [
    ("01420", "Frankfurt/Main", 50.0259, 8.5213), ("07341", "Offenbach-Wetterpark", 50.0900, 8.7862),
    ("01580", "Geisenheim", 49.9859, 7.9548), ("05906", "Mannheim", 49.5063, 8.5584),
    ("01639", "Gießen/Wettenberg", 50.6017, 8.6439), ("07412", "Neuhütten/Spessart", 50.0083, 9.4238),
    ("13674", "Waibstadt", 49.2943, 8.9053), ("07410", "Neu-Ulrichstein", 50.7513, 9.0224),
    ("00161", "Andernach", 50.4237, 7.4202), ("05705", "Würzburg", 49.7704, 9.9576),
    ("02597", "Bad Kissingen", 50.2240, 10.0792), ("03761", "Öhringen", 49.2070, 9.5176),
    ("04177", "Rheinstetten", 48.9726, 8.3301), ("03362", "Mühlacker", 48.9721, 8.8735),
    ("00603", "Königswinter-Heiderhof", 50.7293, 7.2040), ("05029", "Tholey", 49.4737, 7.0385),
    ("02171", "Bad Hersfeld", 50.8520, 9.7377), ("02667", "Köln/Bonn", 50.8645, 7.1575),
    ("04336", "Saarbrücken-Ensheim", 49.2128, 7.1077), ("05100", "Trier-Petrisberg", 49.7479, 6.6583),
    ("04928", "Stuttgart (Schnarrenberg)", 48.8281, 9.2000), ("03098", "Lüdenscheid", 51.2452, 7.6425),
    ("15207", "Schauenburg-Elgershausen", 51.2835, 9.3590), ("00460", "Berus", 49.2641, 6.6868),
    ("04931", "Stuttgart-Echterdingen", 48.6883, 9.2235),
]
FRA = "01420"

# Other global or regional models, scored at FRA only as comparators. They are not inputs of the
# MOS. Their archive may start later than icon_seamless: each is scored on the blocks it covers,
# and the MOS is scored on exactly the same blocks.
COMPARATORS = [("ecmwf_ifs025", "ECMWF IFS"), ("gfs_seamless", "GFS (NOAA)"), ("meteofrance_seamless", "Météo-France")]
COMPARATOR_VARS = ("precipitation", "snowfall")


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


def fetch(client, lat, lon, end, model=MODEL, variables=BASE_VARS):
    """Archived forecasts of one model for one point by month; completed months are cached as immutable."""
    out, notes = {}, []
    hourly = ",".join(var_name(v, d) for v in variables for d in DAYS)
    for first, last in months(START, end):
        url = (f"{URL}?latitude={lat}&longitude={lon}&hourly={hourly}&models={model}"
               f"&start_date={first}&end_date={last}&timezone=UTC")
        try:
            data, _ = client.json(f"previous_runs_{model}", url, immutable=last < end - timedelta(days=3))
            parse_block(data, variables, out)
        except Exception as exc:  # a missing month is skipped, never filled
            notes.append(f"{first:%Y-%m}: {exc}")
    return out, notes


# --- Blocks ------------------------------------------------------------------------------------
def block_start(stamp):
    """Start of the 6-h block that contains the hour ending at stamp (hours ending 01..06 -> block 00)."""
    at = datetime.strptime(stamp, "%Y%m%d%H") - timedelta(hours=1)
    return (at - timedelta(hours=at.hour % BLOCK)).strftime("%Y%m%d%H")


def block_stamps(start):
    at = datetime.strptime(start, "%Y%m%d%H")
    return [(at + timedelta(hours=k)).strftime("%Y%m%d%H") for k in range(1, BLOCK + 1)]


def block_label(hours, start):
    labels = [snow_ml.labelled(hours[s])[1] if s in hours else None for s in block_stamps(start)]
    if any(labels):
        return 1
    return 0 if sum(1 for x in labels if x is False) >= MIN_LABELLED else None


def block_features(pp, rows, lead_hours):
    """rows: the block's forecast hours (dicts t, td, p, snow). Returns the feature vector or None."""
    rows = [r for r in rows if r and all(r.get(k) is not None for k in ("t", "td", "p"))]
    if len(rows) < MIN_HOURS:
        return None
    sigma = snow_ml.sigma_for(pp, lead_hours)
    none, best, tws = 1.0, 0.0, []
    for i, r in enumerate(rows):
        t, td, p = r["t"], min(r["td"], r["t"]), max(0.0, r["p"])
        window = max(x["p"] for x in rows[max(0, i - 1): i + 2])
        occ = snow_ml._logit(pp["occurrence_model"], snow_ml.occurrence_features(p, window, lead_hours))
        typ = snow_ml.p_type(pp, t, td, p, sigma)
        none *= 1 - occ * typ
        if p >= 0.1:
            best = max(best, typ)
        tws.append(snow_ml.wet_bulb(t, td))
    any_p = min(1 - 1e-4, max(1e-4, 1 - none))
    ps = [max(0.0, r["p"]) for r in rows]
    return [math.log(any_p / (1 - any_p)), best, math.log1p(sum(ps)), math.log1p(max(ps)),
            sum(p >= 0.1 for p in ps) / len(ps), sum((r.get("snow") or 0) > 0 and r["p"] >= 0.1 for r in rows) / len(rows),
            min(tws), sum(tws) / len(tws), min(2.0, lead_hours / 24)]


def baselines(pp, rows, lead_hours):
    from .winter import precip_type
    rows = [r for r in rows if r and all(r.get(k) is not None for k in ("t", "td", "p"))]
    rule = icon = False
    none = 1.0
    for r in rows:
        td = min(r["td"], r["t"])
        rule |= precip_type({"precipitation_mm": r["p"], "temperature_c": r["t"], "dew_point_c": r["td"],
                             "wet_bulb_c": snow_ml.wet_bulb(r["t"], td), "snowfall_cm": r.get("snow")}) in ("snow", "mixed", "freezing")
        icon |= (r.get("snow") or 0) > 0 and r["p"] >= 0.1
        hour = snow_ml.predict(pp, r["t"], r["td"], r["p"], r["p"], lead_hours)
        none *= 1 - hour["p_winter_precip"]
    return {"rule": float(rule), "icon_snowfall": float(icon), "snow_pp_v1": 1 - none}


def model_snowfall(rows):
    """Yes/no: does this model forecast snowfall with precipitation in the block? None if it has too few hours."""
    rows = [r for r in rows if r and r.get("p") is not None and r.get("snow") is not None]
    if len(rows) < MIN_HOURS:
        return None
    return float(any(r["snow"] > 0 and r["p"] >= 0.1 for r in rows))


def dataset(station, forecasts, hours, pp, others=None):
    out = []
    starts = sorted({block_start(s) for s in forecasts})
    for start in starts:
        if int(start[4:6]) not in snow_ml.COLD_MONTHS:
            continue
        y = block_label(hours, start)
        if y is None:
            continue
        for day in DAYS:
            rows = [forecasts.get(s, {}).get(day) for s in block_stamps(start)]
            lead = day * 24 + 3
            x = block_features(pp, rows, lead)
            if x is None:
                continue
            item = {"station": station, "start": start, "winter": snow_ml.winter_of(start), "day": day, "y": y, "x": x}
            if station == FRA:
                item["base"] = baselines(pp, rows, lead)
                item["others"] = {m: model_snowfall([f.get(s, {}).get(day) for s in block_stamps(start)])
                                  for m, f in (others or {}).items()}
            out.append(item)
    return out


def block_climatology(hours):
    """Monthly rate of 6-h blocks with winter precipitation at FRA, winters 2000/01-2020/21."""
    counts = {}
    for start in sorted({block_start(s) for s in hours}):
        if snow_ml.winter_of(start) > 2020:
            continue
        y = block_label(hours, start)
        if y is None:
            continue
        c = counts.setdefault(int(start[4:6]), [0, 0])
        c[0] += y; c[1] += 1
    return {m: round(a / b, 5) for m, (a, b) in counts.items() if b}


# --- Evaluation --------------------------------------------------------------------------------
def thresholds(pairs):
    out = []
    events = sum(y for _, y in pairs)
    for th in THRESHOLDS:
        hits = sum(1 for p, y in pairs if p >= th and y)
        false = sum(1 for p, y in pairs if p >= th and not y)
        misses = events - hits
        out.append({"threshold": th, "hits": hits, "misses": misses, "false_alarms": false,
                    "pod": round(hits / events, 3) if events else None,
                    "far": round(false / (hits + false), 3) if hits + false else None,
                    "csi": round(hits / (hits + misses + false), 3) if hits + misses + false else None})
    return out


def calibrated(pairs):
    """pairs (yes/no forecast, observed, winter) -> leave-one-winter-out event rate after 'yes' and after 'no'.

    Turns a yes/no model into a probability without using the scored winter, so its Brier skill
    is a fair comparison with the probabilistic models."""
    out = []
    for f, _, w in pairs:
        same = [o for g, o, v in pairs if v != w and g == f]
        out.append(sum(same) / len(same) if same else f)
    return out


def comparator_scores(items, idx, preds, clim):
    """Each comparator on the blocks it covers, and the MOS and climatology on exactly those blocks."""
    out = {}
    names = sorted({m for i in idx for m in items[i].get("others", {})})
    for m in names:
        sub = [i for i in idx if items[i].get("others", {}).get(m) is not None]
        if not sub:
            out[m] = {"n": 0}
            continue
        ref = snow_ml.scores([(clim.get(int(items[i]["start"][4:6]), 0.0), items[i]["y"]) for i in sub])
        pairs = [(items[i]["others"][m], items[i]["y"], items[i]["winter"]) for i in sub]
        cal = calibrated(pairs)
        out[m] = {"n": len(sub), "events": ref["events"], "climatology_brier": ref["brier"],
                  "first_block": min(items[i]["start"] for i in sub),
                  "yes_no": snow_ml.with_skill(snow_ml.scores([(f, o) for f, o, _ in pairs]), ref["brier"]),
                  "calibrated": snow_ml.with_skill(snow_ml.scores([(c, items[i]["y"]) for c, i in zip(cal, sub)]), ref["brier"]),
                  "mos_same_blocks": snow_ml.with_skill(snow_ml.scores([(preds[i], items[i]["y"]) for i in sub]), ref["brier"]),
                  "mos_best_threshold_same_blocks": max(thresholds([(preds[i], items[i]["y"]) for i in sub]), key=lambda r: r["csi"] or 0)}
    return out


def score_table(items, preds, clim):
    """items: FRA rows with base and y; preds: out-of-fold MOS probabilities in the same order."""
    out = {}
    for day in DAYS:
        idx = [i for i, r in enumerate(items) if r["day"] == day]
        if not idx:
            continue
        ys = [items[i]["y"] for i in idx]
        ref = snow_ml.scores([(clim.get(int(items[i]["start"][4:6]), 0.0), items[i]["y"]) for i in idx])
        block = {"climatology": ref}
        for name in ("rule", "icon_snowfall", "snow_pp_v1"):
            block[name] = snow_ml.with_skill(snow_ml.scores([(items[i]["base"][name], items[i]["y"]) for i in idx]), ref["brier"])
        for name in ("rule", "icon_snowfall"):
            cal = calibrated([(items[i]["base"][name], items[i]["y"], items[i]["winter"]) for i in idx])
            block[f"{name}_calibrated"] = snow_ml.with_skill(snow_ml.scores(list(zip(cal, ys))), ref["brier"])
        block["mos"] = snow_ml.with_skill(snow_ml.scores([(preds[i], items[i]["y"]) for i in idx]), ref["brier"])
        block["comparators"] = comparator_scores(items, idx, preds, clim)
        block["thresholds_mos"] = thresholds([(preds[i], items[i]["y"]) for i in idx])
        block["thresholds_pp"] = thresholds([(items[i]["base"]["snow_pp_v1"], items[i]["y"]) for i in idx])
        block["reliability_mos"] = snow_ml.reliability([(preds[i], items[i]["y"]) for i in idx])
        best = max(block["thresholds_mos"], key=lambda r: r["csi"] or 0)
        block["best_threshold_mos"] = best["threshold"]
        out[str(day)] = block
    return out


def cross_validate(rows, clim):
    fra_items, fra_preds, folds = [], [], {}
    for winter in FOLDS:
        # snow-pp-v1's precipitation calibration used runs issued until 14 Oct 2026: test 2026/27 from 15 Oct only.
        test = [r for r in rows if r["station"] == FRA and r["winter"] == winter and r["start"] >= "2026101500" * (winter == 2026)]
        train = [r for r in rows if r["winter"] != winter]
        if not test or sum(r["y"] for r in train) < 30:
            continue
        model = snow_ml._fit_logistic([r["x"] for r in train], [r["y"] for r in train], C)
        preds = [snow_ml._logit(model, r["x"]) for r in test]
        folds[str(winter)] = {"winter": f"{winter}/{str(winter + 1)[2:]}", "train_rows": len(train),
                              "train_events": sum(r["y"] for r in train), "scores": score_table(test, preds, clim)}
        fra_items += test
        fra_preds += preds
    return fra_items, fra_preds, folds


def build(data_dir, now=None, progress=print):
    now = now or datetime.now(UTC)
    pp = snow_ml.load_artifact()
    if pp is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    fra_hours, _ = snow_ml.station_hours(client, FRA)
    clim = block_climatology(fra_hours)
    rows, notes, stations, sources = [], [], [], []
    for sid, name, lat, lon in STATIONS:
        hours, src = (fra_hours, []) if sid == FRA else snow_ml.station_hours(client, sid, since="2024010100")
        labelled = [k for k, h in hours.items() if k >= "2024010100" and snow_ml.labelled(h)[1] is not None]
        if not labelled:
            notes.append(f"{sid} {name}: no labelled hours")
            continue
        end = datetime.strptime(max(labelled), "%Y%m%d%H").date()
        forecasts, fetch_notes = fetch(client, lat, lon, end)
        notes += [f"{sid}: {n}" for n in fetch_notes]
        others = {}
        if sid == FRA:
            for model, label in COMPARATORS:
                others[model], other_notes = fetch(client, lat, lon, end, model, COMPARATOR_VARS)
                notes += [f"{sid} {model}: {n}" for n in other_notes]
                progress(f"{sid} comparator {label}: {sum(1 for v in others[model].values() if 0 in v)} forecast hours", flush=True)
        part = dataset(sid, forecasts, hours, pp, others)
        rows += part
        events = sum(r["y"] for r in part if r["day"] == 0)
        stations.append({"id": sid, "name": name, "latitude": lat, "longitude": lon, "blocks": sum(1 for r in part if r["day"] == 0), "event_blocks": events})
        sources += src
        progress(f"{sid} {name}: {stations[-1]['blocks']} blocks, {events} with winter precipitation", flush=True)
    fra_items, fra_preds, folds = cross_validate(rows, clim)
    if not fra_items:
        raise SystemExit(f"No FRA test blocks. Notes: {notes[:5]}")
    pooled = score_table(fra_items, fra_preds, clim)
    model = snow_ml._fit_logistic([r["x"] for r in rows], [r["y"] for r in rows], C)
    model["features"] = FEATURES
    best = {day: block["best_threshold_mos"] for day, block in pooled.items()}
    evaluation = {
        "model_version": MODEL_VERSION, "generated_at": iso(now),
        "target": "winter precipitation reported in any hour of a 6-h block (00-06, 06-12, 12-18, 18-24 UTC) at the station",
        "target_kind": "observed_weather_event_not_service_order",
        "inputs": f"Open-Meteo Previous Runs API, {MODEL}: newest run (day 0) and runs 1 and 2 days earlier, at each station",
        "lead_assumption": "day 0 ≈ 0-3 h, day 1 ≈ 24-27 h, day 2 ≈ 48-51 h ahead; publication delay not checked",
        "method": "Leave one winter out: each FRA winter is predicted by a model fitted on all other winters at all stations.",
        "climatology": "monthly rate of 6-h blocks with winter precipitation at FRA, winters 2000/01-2020/21",
        "stations": stations, "training_blocks": len(rows), "training_event_blocks": sum(r["y"] for r in rows),
        "fra_pooled": pooled, "folds": folds, "best_threshold_mos": best, "notes": notes[:30],
        "comparators": [{"model": m, "label": label, "variables": list(COMPARATOR_VARS), "url": URL,
                         "rule": "yes if snowfall > 0 and precipitation >= 0.1 mm in any hour of the block"} for m, label in COMPARATORS],
        "calibrated_note": "yes/no models turned into probabilities by the leave-one-winter-out event rate after 'yes' and after 'no' at FRA",
    }
    artifact = {
        "model_version": MODEL_VERSION, "created_at": iso(now), "status": "provisional",
        "target": "winter precipitation (snow, sleet, graupel, ice pellets, freezing drizzle/rain) in the next 6 hours at the station",
        "target_kind": "observed_weather_event_not_service_order",
        "formula": "logistic regression on 6-h block features of the ICON forecast, incl. snow-pp-v1 hourly probabilities; "
                   "trained on archived forecasts 0-2 days ahead at 25 DWD stations",
        "model": model, "best_threshold": best, "block_hours": BLOCK, "depends_on": snow_ml.MODEL_VERSION,
        "fit": "fitted on all blocks of all stations; scores come from leave-one-winter-out models",
        "sources": [{"url": URL, "model": MODEL, "from": str(START), "stations": [s["id"] for s in stations]},
                    {"dwd": snow_ml.DWD, "products": list(snow_ml.PRODUCTS)}],
    }
    write_json(ARTIFACT, artifact)
    write_json(EVALUATION, evaluation)
    write_json(BLOCKS, block_table(fra_items, fra_preds))
    return artifact, evaluation


def block_table(items, preds):
    """Every FRA test block with its out-of-fold MOS probability and the comparators' forecasts, as columns.

    Lets the results page show single events and bootstrap uncertainty without retraining."""
    others = sorted({m for r in items for m in r.get("others", {})})
    table = {"start": [], "day": [], "winter": [], "observed": [], "mos": [], "rule": [], "icon_snowfall": [], "snow_pp_v1": []}
    table.update({m: [] for m in others})
    for r, p in zip(items, preds):
        table["start"].append(r["start"]); table["day"].append(r["day"]); table["winter"].append(r["winter"])
        table["observed"].append(r["y"]); table["mos"].append(round(p, 4))
        for name in ("rule", "icon_snowfall", "snow_pp_v1"):
            table[name].append(round(r["base"][name], 4))
        for m in others:
            table[m].append(r.get("others", {}).get(m))
    return {"model_version": MODEL_VERSION, "description": "FRA test blocks (6 h, UTC start), leave-one-winter-out MOS "
            "probability and comparator forecasts (yes/no as 1/0, null if the archive lacks the block)", "columns": table}


# --- Live ---------------------------------------------------------------------------------------
def load_artifact(path=ARTIFACT):
    try:
        artifact = json.loads(Path(path).read_text())
        return artifact if artifact.get("model_version") == MODEL_VERSION else None
    except (OSError, ValueError):
        return None


def predict_windows(rows, now, artifact=None, pp=None):
    """P(winter precipitation in the 6 h starting at each hour) for winter.json rows; None near the end or without inputs."""
    artifact = artifact if artifact is not None else load_artifact()
    pp = pp if pp is not None else snow_ml.load_artifact()
    out = []
    for i, r in enumerate(rows):
        window = rows[i:i + BLOCK]
        if artifact is None or pp is None or len(window) < MIN_HOURS:
            out.append(None)
            continue
        lead = max(0.0, (parse_time(r["valid_time"]) - now).total_seconds() / 3600)
        x = block_features(pp, [{"t": w.get("temperature_c"), "td": w.get("dew_point_c"), "p": w.get("precipitation_mm"),
                                 "snow": w.get("snowfall_cm")} for w in window], lead + 3)
        out.append(None if x is None else round(snow_ml._logit(artifact["model"], x), 4))
    return out


def summary(evaluation):
    lines = [f"{MODEL_VERSION}: {evaluation['training_blocks']} training blocks, {evaluation['training_event_blocks']} with winter precipitation, "
             f"{len(evaluation['stations'])} stations"]
    for winter, fold in evaluation["folds"].items():
        bss = {d: b["mos"].get("bss") for d, b in fold["scores"].items()}
        events = {d: b["climatology"]["events"] for d, b in fold["scores"].items()}
        lines.append(f"FRA winter {fold['winter']}: events per day {events}, MOS BSS per day {bss}")
    for day, block in evaluation["fra_pooled"].items():
        lines.append(f"FRA all winters, day {day}: {block['climatology']['events']} event blocks of {block['climatology']['n']}")
        for name in ("climatology", "rule", "rule_calibrated", "icon_snowfall", "icon_snowfall_calibrated", "snow_pp_v1", "mos"):
            s = block.get(name, {})
            lines.append(f"  {name:24} brier {s.get('brier')}  bss {s.get('bss', '-')}  pod {s.get('pod')}  far {s.get('far')}  csi {s.get('csi')}")
        for m, c in block.get("comparators", {}).items():
            if not c.get("n"):
                lines.append(f"  {m:24} no forecasts")
                continue
            y, k, o = c["yes_no"], c["calibrated"], c["mos_same_blocks"]
            lines.append(f"  {m:24} n {c['n']} events {c['events']} from {c['first_block']}: yes/no pod {y.get('pod')} far {y.get('far')} "
                         f"csi {y.get('csi')} | calibrated bss {k.get('bss')} | MOS same blocks bss {o.get('bss')}, best threshold "
                         f"{c['mos_best_threshold_same_blocks']['threshold']} csi {c['mos_best_threshold_same_blocks']['csi']}")
        b = next(r for r in block["thresholds_mos"] if r["threshold"] == block["best_threshold_mos"])
        lines.append(f"  best MOS threshold {b['threshold']}: pod {b['pod']}  far {b['far']}  csi {b['csi']}")
    if evaluation.get("notes"):
        lines.append(f"notes: {evaluation['notes'][:3]}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    _, evaluation = build(args.data_dir)
    print(summary(evaluation))


if __name__ == "__main__":
    main()
