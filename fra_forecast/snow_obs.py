"""snow-mos-v3-obs: today's correction of the next 6-hour window with the latest observation.

snow-mos-v3 plus persistence: was winter precipitation reported in the hour that ends where the
window begins? Round 2 and round 3 showed this as the only clear gain (newest run: Brier skill
0.42 -> 0.50, leave one winter out at FRA). It helps the window that starts now and nothing later,
so live it corrects the first window of each refresh only; every later window keeps snow-mos-v3.
Because the app refreshes hourly, today's forecast is corrected hour by hour as observations come in.

Training: the same rows and folds as snow-mos-v3, plus the DWD 01420 present-weather label of the
hour before each block (newest run only; earlier leads carry the flag 0, as in snow_mos_exp).
Live: the training label (DWD hourly present weather) arrives a day late, so the live input is the
EDDF METAR of that hour (snow, sleet, graupel, ice pellets, freezing drizzle or rain; freezing fog
is not precipitation and is left out, as in the training label). The airport is 4 km from 01420 and
METAR and SYNOP observers differ; this is a documented train/serve difference.

    python -m fra_forecast.snow_obs --data-dir data
"""

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path

from . import snow_ml, snow_mos, snow_mos_v3
from . import snow_mos_exp as exp
from .domain import UTC, iso, parse_time
from .sources import SourceClient, write_json

MODEL_VERSION = "snow-mos-v3-obs"
ARTIFACT = snow_ml.MODEL_DIR / f"{MODEL_VERSION}.json"
EVALUATION = snow_ml.MODEL_DIR / f"{MODEL_VERSION}-evaluation.json"
FEATURES = snow_mos_v3.FEATURES + exp.OBS_FEATURES
PRECIP_FLAGS = ("snow", "freezing", "ice_pellets", "graupel")  # winter_sources.metar_flags keys; not freezing_fog


def vector(x):
    return snow_mos_v3.vector(x) + x["obs"]


# --- Observation input ---------------------------------------------------------------------------
def hour_ending(time):
    """The hour a report belongs to, named by its end: 12:20 and 13:00 -> 13:00."""
    at = parse_time(time)
    top = at.replace(minute=0, second=0, microsecond=0)
    return top + timedelta(hours=1) if at > top else top


def metar_hours(metars):
    """{hour end (ISO): True/False}: winter precipitation in any METAR of that hour; hours without a METAR are absent."""
    out = {}
    for m in metars or []:
        key = iso(hour_ending(m["time"]))
        out[key] = out.get(key, False) or any(bool(m.get(f)) for f in PRECIP_FLAGS)
    return out


def observation(metars, window_first_hour):
    """The input for a window whose first forecast hour ends at window_first_hour: the hour ending one hour earlier
    (where the window begins). None without a METAR in that hour."""
    end = parse_time(window_first_hour) - timedelta(hours=1)
    value = metar_hours(metars).get(iso(end))
    if value is None:
        return None
    reports = [m["time"] for m in metars if iso(hour_ending(m["time"])) == iso(end)]
    return {"winter_precipitation": value, "hour_ending": iso(end), "reports": sorted(reports),
            "source": "EDDF METAR (AWC)", "label_basis": "snow, sleet, graupel, ice pellets, freezing drizzle or rain; not freezing fog"}


# --- Live ---------------------------------------------------------------------------------------
def load_artifact(path=ARTIFACT):
    try:
        artifact = json.loads(Path(path).read_text())
        return artifact if artifact.get("model_version") == MODEL_VERSION else None
    except (OSError, ValueError):
        return None


def correct_first(rows, now, artifact, pp, others, obs):
    """Corrected P(winter precipitation) for the window starting at rows[0]; None without model, inputs or observation."""
    if artifact is None or pp is None or obs is None or len(rows) < snow_mos.MIN_HOURS:
        return None
    lead = max(0.0, (parse_time(rows[0]["valid_time"]) - now).total_seconds() / 3600)
    x = snow_mos_v3.live_features(pp, rows[:snow_mos.BLOCK], others, lead + 3)
    if x is None:
        return None
    return round(snow_ml._logit(artifact["model"], x + [float(obs["winter_precipitation"]), 1.0]), 4)


# --- Training -----------------------------------------------------------------------------------
def day0_scores(table):
    """Brier and skill, plus CSI/POD/FAR at the best-CSI threshold, for the newest run."""
    block = table.get("0")
    if not block:
        return None
    best = max(block["thresholds_mos"], key=lambda r: r["csi"] or 0)
    return {"brier": block["mos"].get("brier"), "bss": block["mos"].get("bss"),
            **{k: best.get(k) for k in ("threshold", "csi", "pod", "far")}}


def build(data_dir, now=None, progress=print):
    now = now or datetime.now(UTC)
    pp = snow_ml.load_artifact()
    if pp is None:
        raise SystemExit("snow-pp-v1 is missing: run python -m fra_forecast.snow_ml first")
    client = SourceClient(Path(data_dir) / "snow_ml")
    rows, clim, stations, notes = exp.collect(client, pp, snow_mos_v3.ICON_FIELDS, comparators=("meteofrance_seamless",), progress=progress)
    items, preds, folds = snow_mos_v3.cross_validate(rows, clim, vector)
    _, base_preds, _ = snow_mos_v3.cross_validate(rows, clim)
    if not items:
        raise SystemExit(f"No FRA test blocks. Notes: {notes[:5]}")
    pooled = snow_mos.score_table(items, preds, clim)
    reference = snow_mos.score_table(items, base_preds, clim)
    model = snow_ml._fit_logistic([vector(r["x"]) for r in rows], [r["y"] for r in rows], snow_mos.C)
    model["features"] = FEATURES
    day0 = [i for i, r in enumerate(items) if r["day"] == 0]
    with_obs = [i for i in day0 if items[i]["x"]["obs"][1] == 1.0]
    evaluation = {
        "model_version": MODEL_VERSION, "generated_at": iso(now), "applies_to": "the window starting now (newest run, day 0)",
        "target": "winter precipitation reported in any hour of a 6-h block at the station",
        "target_kind": "observed_weather_event_not_service_order",
        "method": "Leave one winter out at FRA, same rows and folds as snow-mos-v3; snow-mos-v3 is scored on the same blocks.",
        "observation_input": "DWD 01420 hourly present weather of the hour ending at the block start (training); EDDF METAR live",
        "fra_day0": {"blocks": len(day0), "blocks_with_observation": len(with_obs),
                     "with_observation": day0_scores(pooled), "snow_mos_v3": day0_scores(reference)},
        "fra_pooled": pooled, "snow_mos_v3_pooled": reference, "folds": folds,
        "training_blocks": len(rows), "training_event_blocks": sum(r["y"] for r in rows), "notes": notes[:30],
    }
    artifact = {
        "model_version": MODEL_VERSION, "created_at": iso(now), "status": "provisional",
        "target": "winter precipitation in the next 6 hours at the station", "target_kind": "observed_weather_event_not_service_order",
        "formula": "snow-mos-v3 inputs plus winter precipitation observed in the hour before the window, with an availability flag",
        "model": model, "best_threshold": pooled["0"]["best_threshold_mos"] if "0" in pooled else None,
        "applies_to": "first window of each refresh only", "depends_on": [snow_ml.MODEL_VERSION, snow_mos_v3.MODEL_VERSION],
        "live_observation": "EDDF METAR of the hour before the window (training used DWD 01420 present weather)",
        "fit": "fitted on all blocks of all stations; scores come from leave-one-winter-out models",
    }
    write_json(ARTIFACT, artifact)
    write_json(EVALUATION, evaluation)
    return artifact, evaluation


def summary(evaluation):
    d = evaluation["fra_day0"]
    fmt = lambda s: " ".join(f"{k} {s[k]}" for k in ("brier", "bss", "threshold", "csi", "pod", "far")) if s else "n/a"
    return (f"{MODEL_VERSION}: FRA newest-run blocks {d['blocks']} ({d['blocks_with_observation']} with an observation)\n"
            f"  with observation: {fmt(d['with_observation'])}\n  snow-mos-v3:      {fmt(d['snow_mos_v3'])}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    _, evaluation = build(args.data_dir)
    print(summary(evaluation))


if __name__ == "__main__":
    main()
