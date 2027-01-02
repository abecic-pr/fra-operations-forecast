"""Training experiments for the 6-hour snow model.

Round 1 (12 Dec 2026): which change makes snow-mos-v2 better? All variants are scored exactly like
snow-mos-v2 (leave one winter out, FRA only, same blocks):
  v2            today's features, logistic regression, 25 stations (reproduces snow-mos-v2)
  icon_extra    + more ICON fields: weather code, freezing level, cloud cover, 0 cm soil temperature
  multi_model   + GFS and ECMWF IFS at each station: snowfall yes/no, precipitation, minimum temperature
  both          icon_extra + multi_model (became snow-mos-v3)
  both_hgb      both, with gradient boosting (scikit-learn HistGradientBoosting) instead of logistic regression
  v2_fra_only   today's features, trained on FRA alone (do the 24 other stations help?)

Round 2 (--round 2): what makes snow-mos-v3 better?
  v3            snow-mos-v3's inputs and learner (the round-1 "both" variant)
  v3_t850       + ICON 850 hPa temperature (minimum over the block), if the archive serves it
  v3_obs        + persistence: was winter precipitation observed in the hour before the block? (newest run only)
  v3_t850_obs   both additions
  v3_c03        v3 with stronger regularisation (C = 0.3)
  v3_avg        mean of logistic regression and gradient boosting on v3's inputs

Missing inputs (a field the archive lacks, GFS before Dec 2024, ECMWF before Nov 2025 or for
runs 1-2 days old) become 0 with an availability flag, so every block keeps its row.
Nothing here changes the live model: results go to fra_forecast/models/snow-mos-experiments[-2].json.

    python -m fra_forecast.snow_mos_exp --data-dir data [--round 2]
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

OUTPUT = {1: snow_ml.MODEL_DIR / "snow-mos-experiments.json", 2: snow_ml.MODEL_DIR / "snow-mos-experiments-2.json"}
BLOCKS = {1: snow_ml.MODEL_DIR / "snow-mos-experiments-blocks.json", 2: snow_ml.MODEL_DIR / "snow-mos-experiments-2-blocks.json"}
ICON_EXTRA = ("weather_code", "freezing_level_height", "cloud_cover", "soil_temperature_0cm")
UPPER = ("temperature_850hPa",)
ECMWF_DAYS = (0,)   # the ECMWF archive has the newest run only; live use must match training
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
UPPER_FEATURES = ["t850_min", "t850_available"]
OBS_FEATURES = ["obs_winter_last_hour", "obs_available"]
V3 = ("base", "icon", "models")
VARIANTS = {
    1: [("v2", ("base",), "logistic", "all"),
        ("icon_extra", ("base", "icon"), "logistic", "all"),
        ("multi_model", ("base", "models"), "logistic", "all"),
        ("both", V3, "logistic", "all"),
        ("both_hgb", V3, "hgb", "all"),
        ("v2_fra_only", ("base",), "logistic", "fra")],
    2: [("v3", V3, "logistic", "all"),
        ("v3_t850", V3 + ("upper",), "logistic", "all"),
        ("v3_obs", V3 + ("obs",), "logistic", "all"),
        ("v3_t850_obs", V3 + ("upper", "obs"), "logistic", "all"),
        ("v3_c03", V3, "logistic_c0.3", "all"),
        ("v3_avg", V3, "avg", "all")],
}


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


def probe_icon_fields(client, progress, fields=ICON_EXTRA):
    """Keep only the extra ICON fields the archive serves for today's run and the run a day earlier."""
    lat, lon = snow_mos.STATIONS[0][2], snow_mos.STATIONS[0][3]
    ok = []
    for var in fields:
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


def upper_features(rows):
    values = [r["t850"] for r in rows if r and r.get("t850") is not None]
    return [min(values), 1.0] if len(values) >= snow_mos.MIN_HOURS else [0.0, 0.0]


def obs_features(hours, start, day):
    """Persistence: winter precipitation reported in the hour ending at the block start (newest run only).

    That hour is over before the block begins, like the latest METAR before a live 6-h window."""
    if day != 0 or start not in hours:
        return [0.0, 0.0]
    label = snow_ml.labelled(hours[start])[1]
    return [0.0, 0.0] if label is None else [float(label), 1.0]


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


def dataset(station, icon, others, hours, pp, comparators=None):
    """Rows of block features per lead day. FRA rows also carry the baselines and comparator yes/no
    forecasts that snow_mos.score_table reports (ECMWF and GFS as summarised, Météo-France if fetched)."""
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
            summaries = {m: model_block([f.get(s, {}).get(day) for s in stamps]) if m != "ecmwf" or day in ECMWF_DAYS else None
                         for m, f in others.items()}
            icon_yes = float(any(r and (r.get("snow") or 0) > 0 and (r.get("p") or 0) >= 0.1 for r in rows))
            item = {"station": station, "start": start, "winter": snow_ml.winter_of(start), "day": day, "y": y,
                    "x": {"base": base, "icon": icon_features(rows), "models": model_features(summaries, icon_yes),
                          "upper": upper_features(rows), "obs": obs_features(hours, start, day)}}
            if station == snow_mos.FRA and comparators is not None:
                item["base"] = snow_mos.baselines(pp, rows, day * 24 + 3)
                item["others"] = {"gfs_seamless": (summaries.get("gfs") or {}).get("snow_yes"),
                                  "ecmwf_ifs025": (summaries.get("ecmwf") or {}).get("snow_yes"),
                                  **{m: snow_mos.model_snowfall([f.get(s, {}).get(day) for s in stamps])
                                     for m, f in comparators.items()}}
            out.append(item)
    return out


def features(row, groups):
    return [v for g in groups for v in row["x"][g]]


def feature_names(groups):
    names = {"base": snow_mos.FEATURES, "icon": ICON_FEATURES, "models": MODEL_FEATURES,
             "upper": UPPER_FEATURES, "obs": OBS_FEATURES}
    return [n for g in groups for n in names[g]]


# --- Learners ----------------------------------------------------------------------------------
def fit(learner, X, y):
    if learner.startswith("logistic"):
        c = float(learner.split("_c")[1]) if "_c" in learner else snow_mos.C
        model = snow_ml._fit_logistic(X, y, c)
        return lambda rows: [snow_ml._logit(model, x) for x in rows], model
    if learner == "avg":
        lin, _ = fit("logistic", X, y)
        hgb, _ = fit("hgb", X, y)
        return lambda rows: [(a + b) / 2 for a, b in zip(lin(rows), hgb(rows))], None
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
def collect(client, pp, icon_vars, upper_vars=(), comparators=(), progress=print):
    """Feature rows for all stations. comparators: extra models fetched at FRA only, as yes/no snowfall."""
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
        for group in (icon_vars, upper_vars):
            if group:
                extra, n = fetch(client, lat, lon, end, snow_mos.MODEL, group, snow_mos.START)
                merge(icon, extra)
                n2 += n
        others = {}
        for model, label, first in MODELS:
            tag = "gfs" if model.startswith("gfs") else "ecmwf"
            others[tag], n3 = fetch(client, lat, lon, end, model, MODEL_VARS, first)
            notes += [f"{sid} {model}: {n}" for n in n3]
        comp = None
        if sid == snow_mos.FRA and comparators is not None:
            comp = {}
            for model in comparators:
                comp[model], n4 = snow_mos.fetch(client, lat, lon, end, model, snow_mos.COMPARATOR_VARS)
                notes += [f"{sid} {model}: {n}" for n in n4]
        notes += [f"{sid}: {n}" for n in n1 + n2]
        part = dataset(sid, icon, others, hours, pp, comp)
        rows += part
        covered = {tag: sum(1 for r in part if r["day"] == 0 and r["x"]["models"][4 * k] == 1.0) for k, tag in enumerate(("gfs", "ecmwf"))}
        coverage.append({"id": sid, "name": name, "latitude": lat, "longitude": lon,
                         "blocks": sum(1 for r in part if r["day"] == 0),
                         "event_blocks": sum(r["y"] for r in part if r["day"] == 0),
                         **{f"{t}_blocks": c for t, c in covered.items()}})
        progress(f"{sid} {name}: {coverage[-1]['blocks']} blocks · GFS {covered['gfs']} · ECMWF {covered['ecmwf']}", flush=True)
    return rows, clim, coverage, notes


def build(data_dir, now=None, progress=print, round_no=1):
    now = now or datetime.now(UTC)
    pp = snow_ml.load_artifact()
    if pp is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    icon_vars = probe_icon_fields(client, progress)
    upper_vars = probe_icon_fields(client, progress, UPPER) if round_no == 2 else ()
    rows, clim, coverage, notes = collect(client, pp, icon_vars, upper_vars, progress=progress)
    variants = [v for v in VARIANTS[round_no] if "upper" not in v[1] or upper_vars]
    results, blocks = {}, {}
    for name, groups, learner, stations in variants:
        progress(f"variant {name} …", flush=True)
        scores, items, preds = evaluate(rows, clim, groups, learner, stations)
        results[name] = {"inputs": list(groups), "learner": learner, "stations": stations,
                         "features": feature_names(groups), **scores}
        if not blocks:
            blocks = {"start": [r["start"] for r in items], "day": [r["day"] for r in items],
                      "winter": [r["winter"] for r in items], "observed": [r["y"] for r in items]}
        blocks[name] = [round(p, 4) for p in preds]
    best_groups = max(((g, n) for n, g, l, _ in variants if l.startswith("logistic")),
                      key=lambda t: results[t[1]]["pooled"].get("1", {}).get("bss", -9))[0]
    evaluation = {
        "generated_at": iso(now), "round": round_no, "baseline": variants[0][0], "icon_fields_used": list(icon_vars),
        "upper_fields_used": list(upper_vars),
        "comparators_as_inputs": [{"model": m, "label": label, "archive_from": str(first)} for m, label, first in MODELS],
        "target": "winter precipitation reported in any hour of a 6-h block at FRA (weather event, not a service order)",
        "method": "Leave one winter out (2024/25, 2025/26, 2026/27 from 15 Oct): each FRA winter is predicted by a model "
                  "fitted on all other winters; scores pooled over FRA test blocks; the same blocks for every variant.",
        "training_blocks": len(rows), "training_event_blocks": sum(r["y"] for r in rows), "stations": coverage,
        "variants": results, "drivers_both": drivers(rows, V3),
        "drivers_best_logistic": {"inputs": list(best_groups), "coefficients": drivers(rows, best_groups)}, "notes": notes[:40],
    }
    write_json(OUTPUT[round_no], evaluation)
    write_json(BLOCKS[round_no], {"description": "FRA test blocks (6 h, UTC start) with each variant's leave-one-winter-out probability",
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
    best = evaluation.get("drivers_best_logistic") or {"inputs": list(V3), "coefficients": evaluation["drivers_both"]}
    lines.append(f"strongest inputs ({'+'.join(best['inputs'])}, standardised logistic coefficients): " +
                 ", ".join(f"{d['feature']} {d['coefficient']:+.2f}" for d in best["coefficients"][:8]))
    if evaluation.get("notes"):
        lines.append(f"notes ({len(evaluation['notes'])}): {evaluation['notes'][:3]}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--round", type=int, choices=(1, 2), default=1,
                        help="1: the experiments that led to snow-mos-v3; 2: what makes snow-mos-v3 better")
    args = parser.parse_args()
    print(summary(build(args.data_dir, round_no=args.round)))


if __name__ == "__main__":
    main()
