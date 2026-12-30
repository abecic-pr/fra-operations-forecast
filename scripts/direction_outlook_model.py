"""Builds and evaluates the 4-day outlook of the operating direction (fra_forecast/direction_outlook.py).
Needs numpy, scikit-learn and omfiles.

  python3 scripts/direction_outlook_model.py runs  WORK 2026-09-28 89   archived ECMWF runs, 4 a day (Open-Meteo on AWS)
  python3 scripts/direction_outlook_model.py train WORK                 fits on targets before 1 Nov, scores runs from 1 Nov 2026

WORK holds the movement days and the DWD wind of scripts/direction_change_model.py.
"""
import bisect
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
import glob
import json
import os
from pathlib import Path
import sys

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from direction_change_model import label  # noqa: E402
from fra_forecast import direction_change as D, direction_outlook as O  # noqa: E402

CUT = datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp()


def _run(t):
    try:
        return O.read_run(f"{O.ECMWF}{t:%Y/%m/%d/%H%M}Z/")
    except (OSError, ValueError, RuntimeError) as e:
        return {"at": t.isoformat(), "error": repr(e)[:120]}


def runs(work, first, days):
    with ProcessPoolExecutor(16) as pool:
        out = list(pool.map(_run, [datetime.fromisoformat(first) + timedelta(hours=6 * k) for k in range(4 * days)]))
    (work / "ecmwf.json").write_text(json.dumps([r for r in out if "error" not in r]))
    print(sum("error" not in r for r in out), "runs, failed:", [r for r in out if "error" in r])


def rows(work):
    """One row per run and hour of operation: published, target time, lead h, wind, features, measured wind, 07 in use, 07 at issue."""
    state, _ = label(sorted((x[0], x[2]) for f in glob.glob(str(work / "2026.*.json")) for x in json.load(open(f))["mv"]))
    times, obs, out = [s[0] for s in state], {}, []
    for line in next(work.glob("**/produkt_zehn_min_ff_*_01420.txt")).read_text().splitlines()[1:]:
        p = [x.strip() for x in line.split(";")]
        if p[1] >= "202609" and float(p[3]) >= 0 and float(p[4]) >= 0:
            obs[datetime.strptime(p[1], "%Y%m%d%H%M").replace(tzinfo=timezone.utc).timestamp()] = D.tailwind(float(p[3]) * O.KT, float(p[4]))
    for r in json.loads((work / "ecmwf.json").read_text()):
        published, wind = D._unix(r["published"]), O.hourly(r)
        issue = state[bisect.bisect_right(times, published) - 1][1]
        for t in wind:
            lead, i = (t - published) / 3600, bisect.bisect_left(times, t + 3600) - 1
            seen = [obs[t + 600 * k] for k in range(1, 7) if t + 600 * k in obs]
            if 0 <= lead < O.HORIZON_H and D.operating(t) and len(seen) >= 4 and times[i] >= t:   # a movement within the hour shows the direction
                out.append((published, t, lead, wind[t], *O.features(wind, t, lead, issue), np.mean(seen), state[i][1] == "07", issue == "07"))
    return np.array(out, float)


def train(work):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    A = rows(work)
    fit, test = A[A[:, 1] < CUT], A[A[:, 0] >= CUT]
    slope, offset = np.polyfit(fit[:, 3], fit[:, 9], 1)
    error = lambda B: B[:, 9] - slope * B[:, 3] - offset
    grow, base = np.polyfit(fit[:, 2] / O.HORIZON_H, np.abs(error(fit)), 1)
    scaled = lambda B: error(B) / (base + grow * B[:, 2] / O.HORIZON_H)
    q = np.quantile(scaled(fit), [.1, .25, .75, .9])
    scale, lr = make_pipeline(StandardScaler(), LogisticRegression(C=1, max_iter=2000)).fit(fit[:, 4:9], fit[:, 10])
    coef = lr.coef_[0] / scale.scale_
    intercept = float(lr.intercept_[0] - (coef * scale.mean_).sum())
    chance = 1 / (1 + np.exp(-(intercept + test[:, 4:9] @ coef)))

    def score(m):
        p, y, s = chance[m], test[m, 10], scaled(test[m])
        return {"hours": int(m.sum()), "right": round(float(((p >= .5) == y).mean()), 3), "brier": round(float(np.mean((p - y) ** 2)), 3), "brier_always_the_mean": round(float(y.mean() * (1 - y.mean())), 3),
                "direction_at_issue_right": round(float((test[m, 11] == y).mean()), 3), "inside_80": round(float(((s >= q[0]) & (s <= q[3])).mean()), 3), "inside_50": round(float(((s >= q[1]) & (s <= q[2])).mean()), 3)}
    lead = test[:, 2] // 24
    e = {"from": "2026-11-01", "to": "2026-12-25", "runs": len(set(test[:, 0])), "by_day": [{"day": d + 1, **score(lead == d)} for d in range(4)],
         "reliability": [{"from": a, "to": min(b, 1), "hours": int(m.sum()), "days": len(set(test[m, 1] // 86400)), "on_07": round(float(test[m, 10].mean()), 3)} for a, b in ((0, .1), (.1, .3), (.3, .7), (.7, .9), (.9, 1.01)) if (m := (chance >= a) & (chance < b)).any()]}
    O.MODEL.write_text(json.dumps({"version": "direction-outlook-v1", "calibration": [round(slope, 4), round(offset, 4)], "error_kt": [round(base, 4), round(grow, 4)], "error_quantiles": q.round(4).tolist(),
                                   "features": ["wind", "wind, 6 h", "wind x lead", "wind, 6 h x lead", "direction at issue, fading"], "coefficients": coef.tolist(), "intercept": intercept,
                                   "trained_on": {"runs": len(set(fit[:, 0])), "hours": len(fit), "from": "2026-09-28", "to": "2026-10-31"}, "evaluation": e,
                                   "sources": ["ECMWF IFS 0.25 degree open data through Open-Meteo on AWS (CC BY 4.0)", "adsb.lol globe_history (ODbL 1.0)", "DWD station 1420, 10-minute wind"]}, indent=1) + "\n")
    print(json.dumps(e, indent=1), slope, offset, base, grow, q, coef, intercept)


if __name__ == "__main__":
    command, folder = sys.argv[1], Path(sys.argv[2])
    runs(folder, sys.argv[3], int(sys.argv[4])) if command == "runs" else train(folder)
