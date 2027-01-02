"""Is round 3's gain over v3 more than chance? A paired bootstrap over whole weeks.

Reads fra_forecast/models/snow-mos-experiments-3-blocks.json (the FRA test blocks with each
variant's leave-one-winter-out probability) and resamples calendar weeks within each test
winter. Weeks, not blocks or days, because snowy spells last several days: resampling single
blocks would treat neighbouring, correlated blocks as independent and overstate certainty.

For each lead and variant it reports, against v3 on the same resampled blocks:
- the Brier score difference (no threshold);
- false alarms at v3's detection rate, with the matching threshold chosen again in every
  resample (so threshold choice is part of the uncertainty).

Run: python -m fra_forecast.snow_mos_r3_check [--reps 2000] [--unit week|day]
"""

import argparse
import json
import random
from datetime import datetime
from pathlib import Path

MODELS = Path(__file__).resolve().parent / "models"
BLOCKS = MODELS / "snow-mos-experiments-3-blocks.json"
OUTPUT = MODELS / "snow-mos-experiments-3-check.json"
VARIANTS = ("v3_timing", "v3_hist", "v3_timing_hist", "v3_all")
THRESHOLDS = [x / 100 for x in range(95, 0, -1)]


def load(path=BLOCKS):
    cols = json.loads(Path(path).read_text())["columns"]
    names = list(cols)
    return [dict(zip(names, row)) for row in zip(*(cols[n] for n in names))]


def unit_key(row, unit):
    at = datetime.strptime(row["start"], "%Y%m%d%H")
    if unit == "day":
        return (row["winter"], at.strftime("%Y%m%d"))
    year, week, _ = at.isocalendar()
    return (row["winter"], f"{year}W{week:02d}")


def groups(rows, unit):
    """Rows of one lead, grouped by resampling unit, units listed per winter."""
    by_unit = {}
    for r in rows:
        by_unit.setdefault(unit_key(r, unit), []).append(r)
    per_winter = {}
    for key in by_unit:
        per_winter.setdefault(key[0], []).append(key)
    return by_unit, per_winter


def matched_far(rows, model, pod):
    """False alarms and alarms at the highest threshold whose detection rate reaches pod."""
    events = sum(r["observed"] for r in rows)
    if not events:
        return None
    for t in THRESHOLDS:
        alarms = [r for r in rows if r[model] >= t]
        hits = sum(r["observed"] for r in alarms)
        if hits / events >= pod:
            return len(alarms) - hits, len(alarms)
    alarms = [r for r in rows if r[model] >= 0.01]
    return len(alarms) - sum(r["observed"] for r in alarms), len(alarms)


def best_csi_pod(rows, model):
    best = (-1, 0)
    events = sum(r["observed"] for r in rows)
    for t in THRESHOLDS:
        alarms = [r for r in rows if r[model] >= t]
        hits = sum(r["observed"] for r in alarms)
        denom = len(alarms) + events - hits
        csi = hits / denom if denom else 0
        if csi > best[0]:
            best = (csi, hits / events if events else 0)
    return best[1]


def brier(rows, model):
    return sum((r[model] - r["observed"]) ** 2 for r in rows) / len(rows)


def compare(rows, pod, variants=VARIANTS):
    """Differences variant minus v3 on one sample: Brier, false alarms, FAR (None if no events)."""
    base = matched_far(rows, "v3", pod)
    out = {}
    for v in variants:
        other = matched_far(rows, v, pod)
        if base is None or other is None:
            out[v] = None
            continue
        out[v] = {"brier": brier(rows, v) - brier(rows, "v3"),
                  "false_alarms": other[0] - base[0],
                  "far": (other[0] / other[1] if other[1] else 0) - (base[0] / base[1] if base[1] else 0)}
    return out


def interval(values):
    s = sorted(values)
    n = len(s)
    return [round(s[int(0.025 * (n - 1))], 4), round(s[int(0.975 * (n - 1))], 4)]


def check(rows, reps=2000, unit="week", seed=1, variants=VARIANTS, target=None):
    rng = random.Random(seed)
    report = {}
    for day in sorted({r["day"] for r in rows}):
        lead = [r for r in rows if r["day"] == day]
        pod = target if target is not None else best_csi_pod(lead, "v3")
        observed = compare(lead, pod, variants)
        by_unit, per_winter = groups(lead, unit)
        draws = {v: [] for v in variants}
        for _ in range(reps):
            sample = []
            for keys in per_winter.values():
                for _ in keys:
                    sample.extend(by_unit[rng.choice(keys)])
            for v, d in compare(sample, pod, variants).items():
                if d is not None:
                    draws[v].append(d)
        report[str(day)] = {"target_pod": round(pod, 3), "units": len(by_unit), "variants": {}}
        for v in variants:
            ds = draws[v]
            report[str(day)]["variants"][v] = {
                "observed": {k: round(x, 4) for k, x in observed[v].items()},
                "brier_ci": interval([d["brier"] for d in ds]),
                "false_alarms_ci": interval([d["false_alarms"] for d in ds]),
                "far_ci": interval([d["far"] for d in ds]),
                "share_fewer_false_alarms": round(sum(d["false_alarms"] < 0 for d in ds) / len(ds), 3),
                "share_better_brier": round(sum(d["brier"] < 0 for d in ds) / len(ds), 3),
            }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reps", type=int, default=2000)
    parser.add_argument("--unit", choices=("week", "day"), default="week")
    parser.add_argument("--pods", type=float, nargs="*", default=[],
                        help="extra detection rates to compare at (default: only v3's best-CSI rate per lead)")
    args = parser.parse_args()
    rows = load()
    report = {"best_csi": check(rows, args.reps, args.unit)}
    for pod in args.pods:
        report[f"pod_{pod}"] = check(rows, args.reps, args.unit, target=pod)
    OUTPUT.write_text(json.dumps({"method": f"paired bootstrap over {args.unit}s within each test winter, "
                                            f"{args.reps} resamples; variant minus v3", "points": report}, indent=1))
    for point, leads in report.items():
        print(f"== {point}")
        print_leads(leads, args.unit)
    print(f"written: {OUTPUT}")


def print_leads(report, unit):
    for day, r in report.items():
        print(f"day {day} (v3 detection {r['target_pod']}, {r['units']} {unit}s)")
        for v, s in r["variants"].items():
            o = s["observed"]
            print(f"  {v:15s} false alarms {o['false_alarms']:+.0f} CI {s['false_alarms_ci']} fewer in {s['share_fewer_false_alarms']:.0%}"
                  f" | FAR {o['far']:+.3f} CI {s['far_ci']} | Brier {o['brier']:+.4f} CI {s['brier_ci']} better in {s['share_better_brier']:.0%}")


if __name__ == "__main__":
    main()
