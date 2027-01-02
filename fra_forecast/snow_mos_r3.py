"""Round 3 (13 Dec 2026): fewer false alarms for snow-mos-v3.

Most of v3's false alarms are timing errors: the snow came, but in the 6-h block before or after
the warned one (1 day ahead: 13 of 18 within ±6 h). Round 3 tests two levers, each scored exactly
like snow-mos-v3 (leave one winter out, FRA only, the same test blocks 2024/25-2026/27):

  v3              snow-mos-v3's inputs, trained on the Previous Runs archive from Feb 2024 (reproduces v3)
  v3_timing       + timing inputs: how the block's ICON precipitation is spread over its 6 hours, and the
                    ICON forecast for the block before it (from the same lead, so from runs no newer than
                    the block's own). The block after it is left out: at the newest lead its hours come from
                    runs issued after the block's own forecast, which would leak.
  v3_hist         + two more winters of training rows (2022/23 and 2023/24, newest run only) from the
                    Historical Forecast API: ICON from Nov 2022, GFS from 2021
  v3_timing_hist  both
  v3_all          both + persistence (winter precipitation observed in the hour before the block, newest run)

Besides the usual scores, each variant reports false alarms at the same detection rate as v3
(v3's best-CSI threshold per lead), how many of those false alarms had snow within ±6 h, and false
alarms per calendar day. The history rows also give two extra FRA test winters at the newest lead
(reported apart, so the main comparison keeps the same blocks).

Nothing here changes the live model. Output: fra_forecast/models/snow-mos-experiments-3.json (+ -blocks.json).

    python -m fra_forecast.snow_mos_r3 --data-dir data [--stations 10] [--no-history]
"""

import argparse
from datetime import date, datetime, timedelta
import math
from pathlib import Path
import time
from urllib.error import HTTPError

from . import snow_ml, snow_mos, snow_mos_exp as exp, snow_mos_v3 as v3
from .domain import UTC, iso
from .sources import SourceClient, write_json

OUTPUT = snow_ml.MODEL_DIR / "snow-mos-experiments-3.json"
BLOCKS = snow_ml.MODEL_DIR / "snow-mos-experiments-3-blocks.json"
HIST_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
HIST_START = date(2022, 10, 1)     # ICON's historical archive starts 2022-11-13 (archive probe, 13 Dec 2026)
HIST_END = snow_mos.START - timedelta(days=1)   # from Feb 2024 the Previous Runs archive takes over
HIST_ICON_VARS = snow_mos.BASE_VARS + v3.ICON_FIELDS
HIST_MODELS = (("gfs", "gfs_seamless"),)        # ECMWF's historical archive starts Feb 2024: nothing to add
LABEL_SINCE = "2022100100"
TIMING_FEATURES = ["p_first_half_share", "p_edge_share", "p_peak_position", "timing_wet",
                   "prev_logit_pp", "prev_log_p_sum", "prev_wet_fraction", "prev_tw_min", "prev_available"]
NAMES = {"timing": TIMING_FEATURES}
VARIANTS = [("v3", exp.V3, False), ("v3_timing", exp.V3 + ("timing",), False), ("v3_hist", exp.V3, True),
            ("v3_timing_hist", exp.V3 + ("timing",), True), ("v3_all", exp.V3 + ("timing", "obs"), True)]
NEAR_H = 6


# --- History -----------------------------------------------------------------------------------
def hist_url(lat, lon, first, last, model, variables):
    return (f"{HIST_URL}?latitude={lat}&longitude={lon}&hourly={','.join(variables)}&models={model}"
            f"&start_date={first}&end_date={last}&timezone=UTC")


def parse_hist(data, variables, into):
    """One Historical Forecast response into {stamp: {0: {short: value}}} (the newest run, like day 0)."""
    hourly = data.get("hourly") or {}
    for i, t in enumerate(hourly.get("time", [])):
        stamp = t[:13].replace("-", "").replace("T", "")
        for var in variables:
            values = hourly.get(var)
            if values is not None and i < len(values) and values[i] is not None:
                into.setdefault(stamp, {}).setdefault(0, {})[snow_mos.SHORT[var]] = values[i]
    return into


def fetch_hist(client, lat, lon, model, variables, start=HIST_START, end=HIST_END):
    """Cold months only, by month; every month lies in the past, so all are cached as immutable."""
    out, notes = {}, []
    for first, last in snow_mos.months(start, end):
        if first.month not in snow_ml.COLD_MONTHS:
            continue
        url = hist_url(lat, lon, first, last, model, variables)
        for attempt in range(6):
            try:
                data, _ = client.json(f"historical_forecast_{model}", url, immutable=True)
                parse_hist(data, variables, out)
                break
            except HTTPError as exc:
                if exc.code != 429:
                    notes.append(f"{first:%Y-%m}: {exc}")
                    break
                if attempt == 5:
                    raise exp.RateLimited("Open-Meteo rate limit reached. Months loaded so far are cached: "
                                          "start the same command again later.")
                time.sleep(90)
            except Exception as exc:  # a missing month is skipped, never filled
                notes.append(f"{first:%Y-%m}: {exc}")
                break
    return out, notes


def consistency(hist, prev):
    """Do the Historical Forecast hours match the Previous Runs newest-run hours where both exist?"""
    pairs = [(hist[s][0], prev[s][0]) for s in hist if 0 in hist[s] and s in prev and 0 in prev[s]]
    t = [abs(a["t"] - b["t"]) for a, b in pairs if a.get("t") is not None and b.get("t") is not None]
    p = [(a["p"] >= 0.1) == (b["p"] >= 0.1) for a, b in pairs if a.get("p") is not None and b.get("p") is not None]
    return {"hours": len(pairs), "t_mean_abs_diff_c": round(sum(t) / len(t), 2) if t else None,
            "wet_hour_agreement": round(sum(p) / len(p), 3) if p else None}


# --- Timing features ---------------------------------------------------------------------------
def prev_start(start):
    return (datetime.strptime(start, "%Y%m%d%H") - timedelta(hours=snow_mos.BLOCK)).strftime("%Y%m%d%H")


def timing_features(pp, icon, start, day):
    """How the block's precipitation is spread over its hours, and the ICON block before it (same lead)."""
    rows = [icon.get(s, {}).get(day) or {} for s in snow_mos.block_stamps(start)]
    ps = [max(0.0, r["p"]) if r.get("p") is not None else 0.0 for r in rows]
    total = sum(ps)
    if total >= 0.1:
        out = [sum(ps[:3]) / total, (ps[0] + ps[-1]) / total, ps.index(max(ps)) / (len(ps) - 1), 1.0]
    else:
        out = [0.0, 0.0, 0.0, 0.0]
    prev = snow_mos.block_features(pp, [icon.get(s, {}).get(day) for s in snow_mos.block_stamps(prev_start(start))],
                                   day * 24 + 3)
    return out + ([prev[0], prev[2], prev[4], prev[6], 1.0] if prev else [0.0, 0.0, 0.0, 0.0, 0.0])


def add_timing(rows, pp, icon):
    for r in rows:
        r["x"]["timing"] = timing_features(pp, icon, r["start"], r["day"])
        r["source"] = "historical" if r["start"] < snow_mos.START.strftime("%Y%m%d00") else "previous_runs"
    return rows


# --- Collect -----------------------------------------------------------------------------------
def collect(client, pp, n_stations=None, history=True, progress=print):
    fra_hours, _ = snow_ml.station_hours(client, snow_mos.FRA)
    clim = snow_mos.block_climatology(fra_hours)
    stations = snow_mos.STATIONS[:n_stations] if n_stations else snow_mos.STATIONS
    rows, notes, coverage, check = [], [], [], None
    for sid, name, lat, lon in stations:
        hours = fra_hours if sid == snow_mos.FRA else snow_ml.station_hours(client, sid, since=LABEL_SINCE)[0]
        labelled = [k for k, h in hours.items() if k >= "2024010100" and snow_ml.labelled(h)[1] is not None]
        if not labelled:
            notes.append(f"{sid} {name}: no labelled hours")
            continue
        end = datetime.strptime(max(labelled), "%Y%m%d%H").date()
        icon, n1 = snow_mos.fetch(client, lat, lon, end)
        extra, n2 = exp.fetch(client, lat, lon, end, snow_mos.MODEL, v3.ICON_FIELDS, snow_mos.START)
        exp.merge(icon, extra)
        others = {}
        for model, _, first in exp.MODELS:
            tag = "gfs" if model.startswith("gfs") else "ecmwf"
            others[tag], n3 = exp.fetch(client, lat, lon, end, model, exp.MODEL_VARS, first)
            notes += [f"{sid} {model}: {n}" for n in n3]
        n_hist = 0
        if history:
            hist, n4 = fetch_hist(client, lat, lon, snow_mos.MODEL, HIST_ICON_VARS)
            if sid == snow_mos.FRA:   # one overlap month (Feb 2024) checks that both archives agree
                probe, _ = fetch_hist(client, lat, lon, snow_mos.MODEL, HIST_ICON_VARS,
                                      snow_mos.START, snow_mos.START + timedelta(days=27))
                check = consistency(probe, icon)
            exp.merge(icon, hist)
            for tag, model in HIST_MODELS:
                h, n5 = fetch_hist(client, lat, lon, model, exp.MODEL_VARS)
                exp.merge(others[tag], h)
                notes += [f"{sid} historical {model}: {n}" for n in n5]
            notes += [f"{sid} historical ICON: {n}" for n in n4]
            n_hist = len(hist)
        notes += [f"{sid}: {n}" for n in n1 + n2]
        part = add_timing(exp.dataset(sid, icon, others, hours, pp), pp, icon)
        rows += part
        coverage.append({"id": sid, "name": name, "blocks": sum(1 for r in part if r["day"] == 0),
                         "historical_blocks": sum(1 for r in part if r["source"] == "historical"),
                         "event_blocks": sum(r["y"] for r in part if r["day"] == 0)})
        progress(f"{sid} {name}: {coverage[-1]['blocks']} blocks at the newest lead, "
                 f"{coverage[-1]['historical_blocks']} of them from the history ({n_hist} hours)", flush=True)
    return rows, clim, coverage, notes, check


# --- Evaluation --------------------------------------------------------------------------------
def fit_predict(train, test, groups):
    predict, _ = exp.fit("logistic", [exp.features(r, groups) for r in train], [r["y"] for r in train])
    return predict([exp.features(r, groups) for r in test])


def evaluate(rows, clim, groups, history):
    pool = rows if history else [r for r in rows if r["source"] == "previous_runs"]
    items, preds, folds = [], [], {}
    for winter in snow_mos.FOLDS:
        test = [r for r in rows if r["station"] == snow_mos.FRA and r["winter"] == winter and r["source"] == "previous_runs"
                and r["start"] >= "2026101500" * (winter == 2026)]
        train = [r for r in pool if r["winter"] != winter]
        if not test or sum(r["y"] for r in train) < 30:
            continue
        p = fit_predict(train, test, groups)
        folds[str(winter)] = {"winter": f"{winter}/{str(winter + 1)[2:]}", "train_rows": len(train),
                              "train_events": sum(r["y"] for r in train), "scores": exp.day_scores(test, p, clim)}
        items += test
        preds += p
    return {"pooled": exp.day_scores(items, preds, clim), "folds": folds}, items, preds


def extra_folds(rows, clim, groups):
    """The history winters as FRA test winters (newest lead only): more unseen winters for the same question."""
    out = {}
    for winter in sorted({r["winter"] for r in rows if r["source"] == "historical"}):
        test = [r for r in rows if r["station"] == snow_mos.FRA and r["winter"] == winter and r["day"] == 0]
        train = [r for r in rows if r["winter"] != winter]
        if test and sum(r["y"] for r in test):
            out[str(winter)] = {"winter": f"{winter}/{str(winter + 1)[2:]}", "test_blocks": len(test),
                                "events": sum(r["y"] for r in test),
                                "scores": exp.day_scores(test, fit_predict(train, test, groups), clim).get("0")}
    return out


def alarm_counts(items, preds, threshold, day):
    """False alarms at one threshold: per block, near misses (snow within ±6 h) and per calendar day (UTC)."""
    idx = [i for i, r in enumerate(items) if r["day"] == day]
    observed = {items[i]["start"]: items[i]["y"] for i in idx}

    def near(start):
        at = datetime.strptime(start, "%Y%m%d%H")
        return any(observed.get((at + timedelta(hours=k)).strftime("%Y%m%d%H")) == 1 for k in (-NEAR_H, NEAR_H))
    alarms = [i for i in idx if preds[i] >= threshold]
    hits = sum(items[i]["y"] for i in alarms)
    false = [i for i in alarms if not items[i]["y"]]
    days = {}
    for i in idx:
        d = days.setdefault(items[i]["start"][:8], [0.0, 0])
        d[0], d[1] = max(d[0], preds[i]), max(d[1], items[i]["y"])
    day_alarms = [d for d in days.values() if d[0] >= threshold]
    day_events = sum(d[1] for d in days.values())
    events = sum(items[i]["y"] for i in idx)
    rate = lambda a, b: round(a / b, 3) if b else None
    return {"threshold": threshold, "alarms": len(alarms), "false_alarms": len(false), "far": rate(len(false), len(alarms)),
            "pod": rate(hits, events), "false_alarms_near_snow": sum(near(items[i]["start"]) for i in false),
            "days": {"alarm_days": len(day_alarms), "false_alarm_days": sum(1 for d in day_alarms if not d[1]),
                     "far": rate(sum(1 for d in day_alarms if not d[1]), len(day_alarms)),
                     "pod": rate(sum(d[1] for d in day_alarms), day_events)}}


def matched_threshold(items, preds, day, pod):
    """The highest threshold whose detection rate is at least pod (so false alarms compare at equal detection)."""
    idx = [i for i, r in enumerate(items) if r["day"] == day]
    events = sum(items[i]["y"] for i in idx)
    # The target comes rounded to 3 decimals from the results: compare rounded, or v3 misses its own rate.
    for t in [x / 100 for x in range(95, 0, -1)]:
        if events and round(sum(items[i]["y"] for i in idx if preds[i] >= t) / events, 3) >= pod:
            return t
    return 0.01


def false_alarm_report(results, items, preds_by_variant):
    out = {}
    for day in snow_mos.DAYS:
        base = results["v3"]["pooled"].get(str(day))
        if not base:
            continue
        pod = base["best_threshold"]["pod"] or 0
        out[str(day)] = {"target_pod": pod}
        for name, preds in preds_by_variant.items():
            t = matched_threshold(items, preds, day, pod)
            out[str(day)][name] = alarm_counts(items, preds, t, day)
    return out


# --- Run ---------------------------------------------------------------------------------------
def build(data_dir, n_stations=None, history=True, now=None, progress=print):
    now = now or datetime.now(UTC)
    pp = snow_ml.load_artifact()
    if pp is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    rows, clim, coverage, notes, check = collect(client, pp, n_stations, history, progress)
    variants = [v for v in VARIANTS if history or not v[2]]
    results, blocks, preds_by_variant, items0 = {}, {}, {}, None
    for name, groups, hist in variants:
        progress(f"variant {name} …", flush=True)
        scores, items, preds = evaluate(rows, clim, groups, hist)
        if items0 is None:
            items0 = items
            blocks = {"start": [r["start"] for r in items], "day": [r["day"] for r in items],
                      "winter": [r["winter"] for r in items], "observed": [r["y"] for r in items]}
        assert [r["start"] for r in items] == blocks["start"], "every variant must be scored on the same blocks"
        results[name] = {"inputs": list(groups), "history_rows": hist, **scores,
                         **({"extra_folds": extra_folds(rows, clim, groups)} if hist else {})}
        blocks[name] = [round(p, 4) for p in preds]
        preds_by_variant[name] = preds
    evaluation = {
        "generated_at": iso(now), "round": 3,
        "target": "winter precipitation reported in any hour of a 6-h block at FRA (weather event, not a service order)",
        "method": "Leave one winter out (2024/25, 2025/26, 2026/27 from 15 Oct) on the same FRA test blocks as snow-mos-v3. "
                  "History rows (2022/23, 2023/24, newest run only) are used for training, and as extra test winters "
                  "reported apart. False alarms compare at v3's detection rate.",
        "history": {"url": HIST_URL, "icon_model": snow_mos.MODEL, "from": str(HIST_START), "to": str(HIST_END),
                    "models": [m for _, m in HIST_MODELS], "consistency_with_previous_runs_feb_2024": check} if history else None,
        "timing_features": TIMING_FEATURES,
        "training_blocks": len(rows), "training_event_blocks": sum(r["y"] for r in rows),
        "historical_blocks": sum(1 for r in rows if r["source"] == "historical"), "stations": coverage,
        "variants": results, "false_alarms": false_alarm_report(results, items0, preds_by_variant), "notes": notes[:40],
    }
    write_json(OUTPUT, evaluation)
    write_json(BLOCKS, {"description": "FRA test blocks (6 h, UTC start) with each round-3 variant's leave-one-winter-out probability",
                        "columns": blocks})
    return evaluation


def summary(evaluation):
    lines = [f"training blocks {evaluation['training_blocks']} ({evaluation['training_event_blocks']} with winter precipitation), "
             f"{evaluation['historical_blocks']} from the history"]
    if evaluation.get("history"):
        lines.append(f"history vs Previous Runs (Feb 2024, FRA): {evaluation['history']['consistency_with_previous_runs_feb_2024']}")
    lines.append("variant        | day 0: BSS  CSI  POD  FAR   | day 1: BSS  CSI  POD  FAR   | day 2: BSS  CSI  POD  FAR")
    for name, v in evaluation["variants"].items():
        cells = []
        for day in ("0", "1", "2"):
            s = v["pooled"].get(day, {})
            b = s.get("best_threshold", {})
            cells.append(f"{s.get('bss', float('nan')):6.3f} {b.get('csi') or 0:.3f} {b.get('pod') or 0:.2f} {b.get('far') or 0:.2f} @{b.get('threshold', 0):.2f}")
        lines.append(f"{name:14} | " + " | ".join(cells))
    lines.append("false alarms at v3's detection rate (blocks: false/alarms, near snow ±6 h; days: false/alarm days)")
    for day, rep in evaluation["false_alarms"].items():
        lines.append(f"  day {day} (detect ≥ {rep['target_pod']:.2f}): " + " · ".join(
            f"{n} {r['false_alarms']}/{r['alarms']} ({r['false_alarms_near_snow']} near) days {r['days']['false_alarm_days']}/{r['days']['alarm_days']} @{r['threshold']:.2f}"
            for n, r in rep.items() if n != "target_pod"))
    for name, v in evaluation["variants"].items():
        for f in (v.get("extra_folds") or {}).values():
            s = f["scores"] or {}
            b = s.get("best_threshold", {})
            lines.append(f"extra test winter {f['winter']} ({name}, newest run, {f['events']} events): "
                         f"BSS {s.get('bss')} CSI {b.get('csi')} FAR {b.get('far')}")
    if evaluation.get("notes"):
        lines.append(f"notes ({len(evaluation['notes'])}): {evaluation['notes'][:3]}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--stations", type=int, help="use only the first N stations (FRA first), to save requests")
    parser.add_argument("--no-history", action="store_true", help="skip the Historical Forecast winters 2022/23-2023/24")
    args = parser.parse_args()
    print(summary(build(args.data_dir, args.stations, not args.no_history)))


if __name__ == "__main__":
    main()
