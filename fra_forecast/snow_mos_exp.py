"""Training experiments for the 6-hour snow model: which change makes snow-mos-v2 better?

Variants, all scored exactly like snow-mos-v2 (leave one winter out, FRA only, same blocks):
  v2            today's features, logistic regression, 25 stations (reproduces snow-mos-v2)
  icon_extra    + more ICON fields: weather code, freezing level, cloud cover, 0 cm soil temperature
  multi_model   + GFS and ECMWF IFS at each station: snowfall yes/no, precipitation, minimum temperature
  both          icon_extra + multi_model
  both_hgb      both, with gradient boosting (scikit-learn HistGradientBoosting) instead of logistic regression
  v2_fra_only   today's features, trained on FRA alone (do the 24 other stations help?)

Missing inputs (a field the archive lacks, GFS before Dec 2024, ECMWF before Nov 2025 or for
runs 1-2 days old) become 0 with an availability flag, so every block keeps its row.
Nothing here changes the live model: results go to fra_forecast/models/snow-mos-experiments.json.

    python -m fra_forecast.snow_mos_exp --data-dir data
"""

import argparse
from datetime import date, datetime, timedelta
import math
from pathlib import Path
import time
from urllib.error import HTTPError

from . import snow_ml, snow_mos
from .domain import UTC, iso
from .sources import SourceClient, write_json

OUTPUT = snow_ml.MODEL_DIR / "snow-mos-experiments.json"
BLOCKS = snow_ml.MODEL_DIR / "snow-mos-experiments-blocks.json"
ICON_EXTRA = ("weather_code", "freezing_level_height", "cloud_cover", "soil_temperature_0cm")
MODELS = (("gfs_seamless", "GFS", date(2024, 12, 1)), ("ecmwf_ifs025", "ECMWF IFS", date(2025, 11, 1)))
MODEL_VARS = ("temperature_2m", "precipitation", "snowfall")
SNOW_CODES = {71, 73, 75, 77, 85, 86}
FREEZING_CODES = {56, 57, 66, 67}
LIQUID_CODES = {51, 53, 55, 61, 63, 65, 80, 81, 82}
PROBE = (date(2025, 1, 1), date(2025, 1, 31))

ICON_FEATURES = ["wc_snow_fraction", "wc_freezing_fraction", "wc_liquid_fraction", "wc_available",
                 "freezing_level_min_km", "freezing_level_available", "cloud_cover_mean", "cloud_cover_available",
                 "soil_t0_min", "soil_t0_available"]
MODEL_FEATURES = [f"{tag}_{name}" for tag in ("gfs", "ecmwf") for name in ("available", "snow_yes", "log_p_sum", "t_min")] + \
                 ["models_snow_share"]
VARIANTS = [
    ("v2", ("base",), "logistic", "all"),
    ("icon_extra", ("base", "icon"), "logistic", "all"),
    ("multi_model", ("base", "models"), "logistic", "all"),
    ("both", ("base", "icon", "models"), "logistic", "all"),
    ("both_hgb", ("base", "icon", "models"), "hgb", "all"),
    ("v2_fra_only", ("base",), "logistic", "fra"),
]


class RateLimited(SystemExit):
    pass


def fetch(client, lat, lon, end, model, variables, start):
    """Like snow_mos.fetch, but waits out Open-Meteo's rate limit and stops cleanly if it persists.

    Completed months are cached, so a stopped run resumes where it ended."""
    out, notes = {}, []
    hourly = ",".join(snow_mos.var_name(v, d) for v in variables for d in snow_mos.DAYS)
    for first, last in snow_mos.months(start, end):
        url = (f"{snow_mos.URL}?latitude={lat}&longitude={lon}&hourly={hourly}&models={model}"
               f"&start_date={first}&end_date={last}&timezone=UTC")
        for attempt in range(6):
            try:
                data, _ = client.json(f"previous_runs_{model}", url, immutable=last < end - timedelta(days=3))
                snow_mos.parse_block(data, variables, out)
                break
            except HTTPError as exc:
                if exc.code != 429:
                    notes.append(f"{first:%Y-%m}: {exc}")
                    break
                if attempt == 5:
                    raise RateLimited("Open-Meteo rate limit reached. Months loaded so far are cached: "
                                      "start the same command again later (the daily limit resets at midnight UTC).")
                time.sleep(90)
            except Exception as exc:  # a missing month is skipped, never filled
                notes.append(f"{first:%Y-%m}: {exc}")
                break
    return out, notes


def probe_icon_fields(client, progress):
    """Keep only the extra ICON fields the archive serves for today's run and the run a day earlier."""
    lat, lon = snow_mos.STATIONS[0][2], snow_mos.STATIONS[0][3]
    ok = []
    for var in ICON_EXTRA:
        data, notes = fetch(client, lat, lon, PROBE[1], snow_mos.MODEL, (var,), PROBE[0])
        short = snow_mos.SHORT[var]
        days = {d for v in data.values() for d, row in v.items() if short in row}
        good = not notes and {0, 1} <= days
        progress(f"ICON field {var}: {'used' if good else 'not available'}{(' (' + notes[0] + ')') if notes else ''}", flush=True)
        if good:
            ok.append(var)
    return tuple(ok)


def merge(into, extra):
    for stamp, days in extra.items():
        for day, row in days.items():
            into.setdefault(stamp, {}).setdefault(day, {}).update(row)
    return into


# --- Features ----------------------------------------------------------------------------------
def icon_features(rows):
    rows = [r or {} for r in rows]
    out = []
    codes = [r["wc"] for r in rows if r.get("wc") is not None]
    if len(codes) >= snow_mos.MIN_HOURS:
        out += [sum(c in SNOW_CODES for c in codes) / len(codes), sum(c in FREEZING_CODES for c in codes) / len(codes),
                sum(c in LIQUID_CODES for c in codes) / len(codes), 1.0]
    else:
        out += [0.0, 0.0, 0.0, 0.0]
    for key, agg, scale in (("fl", min, 1000.0), ("cc", lambda v: sum(v) / len(v), 100.0), ("ts", min, 1.0)):
        values = [r[key] for r in rows if r.get(key) is not None]
        out += [agg(values) / scale, 1.0] if len(values) >= snow_mos.MIN_HOURS else [0.0, 0.0]
    return out


def model_block(rows):
    """One model's block summary, or None with too few hours."""
    rows = [r for r in rows if r and all(r.get(k) is not None for k in ("t", "p", "snow"))]
    if len(rows) < snow_mos.MIN_HOURS:
        return None
    return {"snow_yes": float(any(r["snow"] > 0 and r["p"] >= 0.1 for r in rows)),
            "log_p_sum": math.log1p(sum(max(0.0, r["p"]) for r in rows)), "t_min": min(r["t"] for r in rows)}


def model_features(summaries, icon_snow_yes):
    out, votes = [], [icon_snow_yes]
    for tag in ("gfs", "ecmwf"):
        s = summaries.get(tag)
        if s is None:
            out += [0.0, 0.0, 0.0, 0.0]
        else:
            out += [1.0, s["snow_yes"], s["log_p_sum"], s["t_min"]]
            votes.append(s["snow_yes"])
    return out + [sum(votes) / len(votes)]


def dataset(station, icon, others, hours, pp):
    out = []
    for start in sorted({snow_mos.block_start(s) for s in icon}):
        if int(start[4:6]) not in snow_ml.COLD_MONTHS:
            continue
        y = snow_mos.block_label(hours, start)
        if y is None:
            continue
        stamps = snow_mos.block_stamps(start)
        for day in snow_mos.DAYS:
            rows = [icon.get(s, {}).get(day) for s in stamps]
            base = snow_mos.block_features(pp, rows, day * 24 + 3)
            if base is None:
                continue
            summaries = {m: model_block([f.get(s, {}).get(day) for s in stamps]) for m, f in others.items()}
            icon_yes = float(any(r and (r.get("snow") or 0) > 0 and (r.get("p") or 0) >= 0.1 for r in rows))
            out.append({"station": station, "start": start, "winter": snow_ml.winter_of(start), "day": day, "y": y,
                        "x": {"base": base, "icon": icon_features(rows), "models": model_features(summaries, icon_yes)}})
    return out


def features(row, groups):
    return [v for g in groups for v in row["x"][g]]


def feature_names(groups):
    names = {"base": snow_mos.FEATURES, "icon": ICON_FEATURES, "models": MODEL_FEATURES}
    return [n for g in groups for n in names[g]]


# --- Learners ----------------------------------------------------------------------------------
def fit(learner, X, y):
    if learner == "logistic":
        model = snow_ml._fit_logistic(X, y, snow_mos.C)
        return lambda rows: [snow_ml._logit(model, x) for x in rows], model
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    clf = HistGradientBoostingClassifier(learning_rate=0.05, max_iter=300, max_leaf_nodes=15, min_samples_leaf=80,
                                         l2_regularization=1.0, early_stopping=False, random_state=0)
    clf.fit(np.asarray(X, float), np.asarray(y, int))
    return lambda rows: [float(p) for p in clf.predict_proba(np.asarray(rows, float))[:, 1]], None


def evaluate(rows, clim, groups, learner, stations):
    pool = rows if stations == "all" else [r for r in rows if r["station"] == snow_mos.FRA]
    items, preds, folds = [], [], {}
    for winter in snow_mos.FOLDS:
        test = [r for r in rows if r["station"] == snow_mos.FRA and r["winter"] == winter
                and r["start"] >= "2026101500" * (winter == 2026)]
        train = [r for r in pool if r["winter"] != winter]
        if not test or sum(r["y"] for r in train) < 30:
            continue
        predict, _ = fit(learner, [features(r, groups) for r in train], [r["y"] for r in train])
        p = predict([features(r, groups) for r in test])
        folds[str(winter)] = {"winter": f"{winter}/{str(winter + 1)[2:]}", "train_rows": len(train),
                              "train_events": sum(r["y"] for r in train), "scores": day_scores(test, p, clim)}
        items += test
        preds += p
    return {"pooled": day_scores(items, preds, clim), "folds": folds}, items, preds


def day_scores(items, preds, clim):
    out = {}
    for day in snow_mos.DAYS:
        idx = [i for i, r in enumerate(items) if r["day"] == day]
        if not idx:
            continue
        ref = snow_ml.scores([(clim.get(int(items[i]["start"][4:6]), 0.0), items[i]["y"]) for i in idx])
        pairs = [(preds[i], items[i]["y"]) for i in idx]
        result = snow_ml.with_skill(snow_ml.scores(pairs), ref["brier"])
        table = snow_mos.thresholds(pairs)
        result["best_threshold"] = max(table, key=lambda r: r["csi"] or 0)
        result["thresholds"] = table
        result["reliability"] = snow_ml.reliability(pairs)
        out[str(day)] = result
    return out


def drivers(rows, groups):
    """Standardised logistic coefficients of the model fitted on all blocks: which inputs matter most."""
    _, model = fit("logistic", [features(r, groups) for r in rows], [r["y"] for r in rows])
    named = sorted(zip(feature_names(groups), model["coef"]), key=lambda t: -abs(t[1]))
    return [{"feature": n, "coefficient": c} for n, c in named]


# --- Run ---------------------------------------------------------------------------------------
def build(data_dir, now=None, progress=print):
    now = now or datetime.now(UTC)
    pp = snow_ml.load_artifact()
    if pp is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    icon_vars = probe_icon_fields(client, progress)
    fra_hours, _ = snow_ml.station_hours(client, snow_mos.FRA)
    clim = snow_mos.block_climatology(fra_hours)
    rows, notes, coverage = [], [], []
    for sid, name, lat, lon in snow_mos.STATIONS:
        hours = fra_hours if sid == snow_mos.FRA else snow_ml.station_hours(client, sid, since="2024010100")[0]
        labelled = [k for k, h in hours.items() if k >= "2024010100" and snow_ml.labelled(h)[1] is not None]
        if not labelled:
            notes.append(f"{sid} {name}: no labelled hours")
            continue
        end = datetime.strptime(max(labelled), "%Y%m%d%H").date()
        icon, n1 = snow_mos.fetch(client, lat, lon, end)
        n2 = []
        if icon_vars:
            extra, n2 = fetch(client, lat, lon, end, snow_mos.MODEL, icon_vars, snow_mos.START)
            merge(icon, extra)
        others = {}
        for model, label, first in MODELS:
            tag = "gfs" if model.startswith("gfs") else "ecmwf"
            others[tag], n3 = fetch(client, lat, lon, end, model, MODEL_VARS, first)
            notes += [f"{sid} {model}: {n}" for n in n3]
        notes += [f"{sid}: {n}" for n in n1 + n2]
        part = dataset(sid, icon, others, hours, pp)
        rows += part
        covered = {tag: sum(1 for r in part if r["day"] == 0 and r["x"]["models"][4 * k] == 1.0) for k, tag in enumerate(("gfs", "ecmwf"))}
        coverage.append({"id": sid, "name": name, "blocks": sum(1 for r in part if r["day"] == 0), **{f"{t}_blocks": c for t, c in covered.items()}})
        progress(f"{sid} {name}: {coverage[-1]['blocks']} blocks · GFS {covered['gfs']} · ECMWF {covered['ecmwf']}", flush=True)
    results, blocks = {}, {}
    for name, groups, learner, stations in VARIANTS:
        progress(f"variant {name} …", flush=True)
        scores, items, preds = evaluate(rows, clim, groups, learner, stations)
        results[name] = {"inputs": list(groups), "learner": learner, "stations": stations,
                         "features": feature_names(groups), **scores}
        if not blocks:
            blocks = {"start": [r["start"] for r in items], "day": [r["day"] for r in items],
                      "winter": [r["winter"] for r in items], "observed": [r["y"] for r in items]}
        blocks[name] = [round(p, 4) for p in preds]
    evaluation = {
        "generated_at": iso(now), "baseline": "v2", "icon_fields_used": list(icon_vars),
        "comparators_as_inputs": [{"model": m, "label": label, "archive_from": str(first)} for m, label, first in MODELS],
        "target": "winter precipitation reported in any hour of a 6-h block at FRA (weather event, not a service order)",
        "method": "Leave one winter out (2024/25, 2025/26, 2026/27 from 15 Oct): each FRA winter is predicted by a model "
                  "fitted on all other winters; scores pooled over FRA test blocks; the same blocks for every variant.",
        "training_blocks": len(rows), "training_event_blocks": sum(r["y"] for r in rows), "stations": coverage,
        "variants": results, "drivers_both": drivers(rows, ("base", "icon", "models")), "notes": notes[:40],
    }
    write_json(OUTPUT, evaluation)
    write_json(BLOCKS, {"description": "FRA test blocks (6 h, UTC start) with each variant's leave-one-winter-out probability",
                        "columns": blocks})
    return evaluation


def summary(evaluation):
    lines = [f"training blocks {evaluation['training_blocks']} ({evaluation['training_event_blocks']} with winter precipitation); "
             f"ICON fields used: {', '.join(evaluation['icon_fields_used']) or 'none'}",
             "variant        | day 0: BSS  CSI  POD  FAR   | day 1: BSS  CSI  POD  FAR   | day 2: BSS  CSI  POD  FAR   | per-winter BSS min"]
    for name, v in evaluation["variants"].items():
        cells = []
        for day in ("0", "1", "2"):
            s = v["pooled"].get(day, {})
            b = s.get("best_threshold", {})
            cells.append(f"{s.get('bss', float('nan')):6.3f} {b.get('csi') or 0:.3f} {b.get('pod') or 0:.2f} {b.get('far') or 0:.2f} @{b.get('threshold', 0):.2f}")
        worst = min((s.get("bss", 9) for f in v["folds"].values() for s in f["scores"].values()), default=float("nan"))
        lines.append(f"{name:14} | " + " | ".join(cells) + f" | {worst:.3f}")
    lines.append("strongest inputs (variant both, standardised logistic coefficients): " +
                 ", ".join(f"{d['feature']} {d['coefficient']:+.2f}" for d in evaluation["drivers_both"][:8]))
    if evaluation.get("notes"):
        lines.append(f"notes ({len(evaluation['notes'])}): {evaluation['notes'][:3]}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    print(summary(build(args.data_dir)))


if __name__ == "__main__":
    main()
