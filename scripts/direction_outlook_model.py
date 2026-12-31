"""Builds and evaluates the 4-day outlook of the operating direction (fra_forecast/direction_outlook.py).
Needs numpy, scikit-learn, scipy and omfiles.

  python3 scripts/direction_outlook_model.py runs  WORK 2026-09-28 89   archived ECMWF runs, 4 a day (Open-Meteo on AWS)
  python3 scripts/direction_outlook_model.py train WORK                 v1, lead time only: fits on targets before 1 Nov, scores runs from 1 Nov 2026
  python3 scripts/direction_outlook_model.py ensemble WORK 2026-10-31 61  archived ensemble runs, 2 a day; the archive starts on 31 Oct 2026
  python3 scripts/direction_outlook_model.py spread WORK                v2, with the spread: fits on November, scores December, and the other way round
  python3 scripts/direction_outlook_model.py near WORK                  after spread: how long the present miss lasts, fitted on November, scored on December, and the other way round

WORK holds the movement days and the DWD wind of scripts/direction_change_model.py.
"""
import bisect
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
import glob
import json
import math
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
    O.WITHOUT_ENSEMBLE.write_text(json.dumps({"version": "direction-outlook-v1", "calibration": [round(slope, 4), round(offset, 4)], "error_kt": [round(base, 4), round(grow, 4)], "error_quantiles": q.round(4).tolist(),
                                   "features": ["wind", "wind, 6 h", "wind x lead", "wind, 6 h x lead", "direction at issue, fading"], "coefficients": coef.tolist(), "intercept": intercept,
                                   "trained_on": {"runs": len(set(fit[:, 0])), "hours": len(fit), "from": "2026-09-28", "to": "2026-10-31"}, "evaluation": e,
                                   "sources": ["ECMWF IFS 0.25 degree open data through Open-Meteo on AWS (CC BY 4.0)", "adsb.lol globe_history (ODbL 1.0)", "DWD station 1420, 10-minute wind"]}, indent=1) + "\n")
    print(json.dumps(e, indent=1), slope, offset, base, grow, q, coef, intercept)


def _ensemble(t):
    try:
        return O.read_ensemble(f"{O.ENSEMBLE}{t:%Y/%m/%d/%H%M}Z/")
    except (OSError, ValueError, RuntimeError) as e:
        return {"at": t.isoformat(), "error": repr(e)[:120]}


def ensemble(work, first, days):
    with ProcessPoolExecutor(8) as pool:
        out = list(pool.map(_ensemble, [datetime.fromisoformat(first) + timedelta(hours=6 * k) for d in range(days) for k in (4 * d, 4 * d + 1)]))
    (work / "ecmwf-ensemble.json").write_text(json.dumps([r for r in out if "error" not in r]))
    print(sum("error" not in r for r in out), "runs, failed:", [r for r in out if "error" in r])


def spread(work):
    """Every ECMWF run is paired with the newest ensemble run published before it, as in operation."""
    from scipy.optimize import minimize
    apart = sorted(json.loads((work / "ecmwf-ensemble.json").read_text()), key=lambda r: D._unix(r["published"]))
    since, A, B = [D._unix(r["published"]) for r in apart], rows(work), []
    single = {D._unix(r["published"]): O.hourly(r) for r in json.loads((work / "ecmwf.json").read_text())}
    mixed = {p: O.blend(single[p], {float(t): v for t, v in apart[bisect.bisect_right(since, p) - 1]["hours"].items()}) for p in set(A[:, 0]) if p >= since[0]}
    A = np.array([x for x in A if x[0] in mixed and x[1] in mixed[x[0]]])
    M = np.array([mixed[x[0]][x[1]] for x in A])
    lead, seen, on07, held = A[:, 2], A[:, 9], A[:, 10], np.where(A[:, 11] > 0, 1, -1) * np.exp(-A[:, 2] / 24)
    split = datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()
    november, december = A[:, 1] < split, A[:, 0] >= split
    chance = lambda c: 1 / (1 + np.exp(-np.clip((c[0] + c[1] * M[:, 0] + c[2] * M[:, 1]) / np.sqrt(1 + (c[4] * M[:, 2]) ** 2) + c[3] * held, -60, 60)))
    loss = lambda p, m: -float(np.mean(np.log(np.where(on07[m] == 1, p[m], 1 - p[m]).clip(1e-4))))
    options = {"maxiter": 6000, "maxfev": 6000, "xatol": 1e-4, "fatol": 1e-7}

    def fit(m):
        c = minimize(lambda c: loss(chance(c), m) + 1e-3 * np.sum(np.square(c[1:])), [-1, 1, .5, 1, .5], method="Nelder-Mead", options=options).x
        line = np.polyfit(M[m, 0], seen[m], 1)
        e = seen - np.polyval(line, M[:, 0])
        width = lambda s: np.hypot(s[0], s[1] * M[:, 2])
        s = np.abs(minimize(lambda s: np.mean(np.log(width(s)[m]) + np.abs(e[m]) / width(s)[m]), [2, 1], method="Nelder-Mead").x)
        z = e / width(s)
        return {"chance": chance(c), "z": z, "q": np.quantile(z[m], [.1, .25, .75, .9]), "coefficients": c, "line": line, "error": s}

    def score(m, p, y=on07):
        return {"hours": int(m.sum()), "right": round(float(((p[m] >= .5) == y[m]).mean()), 3), "brier": round(float(np.mean((p[m] - y[m]) ** 2)), 3)}
    a, b, days = fit(november), fit(december), lead // 24
    old = O.load(O.WITHOUT_ENSEMBLE)
    v1 = 1 / (1 + np.exp(-(old["intercept"] + A[:, 4:9] @ np.array(old["coefficients"]))))
    crossed = np.where(december, a["chance"], b["chance"])  # each month scored by the model that has not seen it
    inside = lambda m, lo, hi: round(float(np.mean([(f["z"][k] >= f["q"][lo]) & (f["z"][k] <= f["q"][hi]) for f, k in ((a, december & m), (b, november & m)) for k in np.flatnonzero(k)])), 3)
    use = november | december
    miss = lambda p, m, lo, hi: (lambda k: {"claimed_wrong_from": lo, "to": hi, "hours": int(k.sum()), "days": len(set(A[k, 1] // 86400)), "wrong": round(float(((p[k] >= .5) != on07[k]).mean()), 3)})(m & (np.minimum(p, 1 - p) >= lo) & (np.minimum(p, 1 - p) < hi))
    e = {"from": "2026-10-31", "to": "2026-12-25", "days": len(set(A[use, 1] // 86400)), "how": "November scored by a fit on December and December by a fit on November",
         "by_day": [{"day": d + 1, **score(use & (days == d), crossed), "brier_without_ensemble": score(use & (days == d), v1)["brier"], "inside_80": inside(days == d, 0, 3), "inside_50": inside(days == d, 1, 2)} for d in range(4)],
         "shipped_model_december": [{"day": d + 1, **score(december & (days == d), a["chance"]), "right_without_ensemble": score(december & (days == d), v1)["right"], "brier_without_ensemble": score(december & (days == d), v1)["brier"]} for d in range(4)],
         "claimed_against_wrong": [miss(crossed, use, lo, hi) for lo, hi in ((0, .05), (.05, .15), (.15, .3), (.3, .501))],
         "wind_error_by_spread_kt": [{"spread": round(float(M[m, 2].mean()), 2), "rmse": round(float((seen - np.polyval(a["line"], M[:, 0]))[m].std()), 2)} for lo, hi in zip(np.quantile(M[use, 2], [0, .2, .4, .6, .8]), np.quantile(M[use, 2], [.2, .4, .6, .8, 1])) for m in [use & (M[:, 2] >= lo) & (M[:, 2] <= hi)]]}
    # how far the next run moves the chance of the same hour: December, direction in use held at 25, hours between 5 and 95 %
    of, moved = {}, []
    judge = {"coefficients": a["coefficients"]}
    for p in sorted(p for p in mixed if p >= split):
        of[p] = {t: 1 / (1 + math.exp(-max(-60, min(60, O.judge(judge, *mixed[p][t], (t - p) / 3600, "25"))))) for t in mixed[p] if D.operating(t) and 0 <= t - p < O.HORIZON_H * 3600}
    for p, q in zip(sorted(of), sorted(of)[1:]):
        moved += [((t - q) // 86400, abs(of[q][t] - of[p][t])) for t in of[q] if q - p < 9 * 3600 and t in of[p] and .05 <= of[p][t] <= .95]
    e["run_to_run"] = [{"day": d + 1, "hours": len(m), "mean": round(float(np.mean(m)), 3), "nine_of_ten_within": round(float(np.quantile(m, .9)), 3)} for d in range(4) for m in [[v for k, v in moved if k == d]]]
    # among some 80 hours one is nearly always beyond that, so the console names a shift only from a multiple that 1 run in 5 reaches
    usual, most = [d["nine_of_ten_within"] for d in e["run_to_run"]], []
    for p, q in zip(sorted(of), sorted(of)[1:]):
        if q - p < 9 * 3600:
            most.append(max(abs(of[q][t] - of[p][t]) / usual[min(3, int((t - q) // 86400))] for t in of[q] if t in of[p]))
    e["named_from"] = round(float(np.quantile(most, .8)), 2)
    print("run pairs", len(most), "named with factor 1:", round(float(np.mean(np.array(most) > 1)), 2))
    O.MODEL.write_text(json.dumps({"version": "direction-outlook-v2", "calibration": a["line"].round(4).tolist(), "error_kt": a["error"].round(4).tolist(), "error_quantiles": a["q"].round(4).tolist(),
                                   "features": ["intercept", "wind", "wind, 6 h", "direction at issue, fading", "softening by spread"], "coefficients": a["coefficients"].round(5).tolist(),
                                   "trained_on": {"runs": len(set(A[november, 0])), "hours": int(november.sum()), "from": "2026-10-31", "to": "2026-11-30"}, "evaluation": e,
                                   "sources": ["ECMWF IFS 0.25 degree and ECMWF ensemble Europe through Open-Meteo on AWS (CC BY 4.0)", "adsb.lol globe_history (ODbL 1.0)", "DWD station 1420, 10-minute wind"]}, indent=1) + "\n")
    print(json.dumps(json.loads(O.MODEL.read_text())))


def near(work):
    """How much of the forecast's miss over the last hour is still there k hours later: weight * exp(-k / hours)."""
    from scipy.optimize import minimize
    m, obs = json.loads(O.MODEL.read_text()), {}
    for line in next(work.glob("**/produkt_zehn_min_ff_*_01420.txt")).read_text().splitlines()[1:]:
        p = [x.strip() for x in line.split(";")]
        if p[1] >= "202610" and float(p[3]) >= 0 and float(p[4]) >= 0:
            t = datetime.strptime(p[1], "%Y%m%d%H%M").replace(tzinfo=timezone.utc).timestamp()
            obs.setdefault((t - 1) // 3600 * 3600, []).append(D.tailwind(float(p[3]) * O.KT, float(p[4])))
    obs = {t: np.mean(w) for t, w in obs.items() if len(w) >= 4}
    singles, apart = (sorted(json.loads((work / f).read_text()), key=lambda r: D._unix(r["published"])) for f in ("ecmwf.json", "ecmwf-ensemble.json"))
    since, since2 = [D._unix(r["published"]) for r in singles], [D._unix(r["published"]) for r in apart]
    slope, offset = m["calibration"]
    out, last = [], {}
    for now in np.arange(CUT, max(obs), 3600):
        i, j = bisect.bisect_right(since, now) - 1, bisect.bisect_right(since2, now) - 1
        if (i, j) not in last:
            last = {(i, j): O.blend(O.hourly(singles[i]), {float(t): v for t, v in apart[j]["hours"].items()})}
        mixed = last[i, j]
        if now - 3600 in mixed and now - 3600 in obs and now - since[i] < O.KEEP_S:
            wrong = lambda t: obs[t] - slope * mixed[t][0] - offset
            out += [(now, k, wrong(now - 3600), wrong(now + 3600 * k), mixed[now + 3600 * k][2]) for k in range(90) if now + 3600 * k in mixed and now + 3600 * k in obs]
    now, k, miss, error, spread_kt = np.array(out, float).T
    split = datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()
    november, december, width = now + 3600 * k < split, now >= split, np.hypot(m["error_kt"][0], m["error_kt"][1] * spread_kt)

    def fit(part):
        part = part & (k <= 30)
        return minimize(lambda c: np.mean((error[part] - c[0] * np.exp(-k[part] / c[1]) * miss[part]) ** 2), [.8, 4], method="Nelder-Mead").x

    def score(c, part, q):
        w, rows = c[0] * np.exp(-k / c[1]), []
        z = (error - w * miss) / (width * np.sqrt(1 - w ** 2))
        for lo, hi in ((0, 0), (1, 1), (2, 2), (3, 5), (6, 11), (12, 23), (24, 89)):
            s = part & (k >= lo) & (k <= hi)
            rows.append({"hours_ahead": [lo, hi], "rmse_before_kt": round(float(np.sqrt(np.mean(error[s] ** 2))), 2), "rmse_kt": round(float(np.sqrt(np.mean((error - w * miss)[s] ** 2))), 2),
                         "inside_80": round(float(np.mean((z[s] >= q[0]) & (z[s] <= q[3]))), 3)})
        return rows
    c, back = fit(november), fit(december)
    m["version"], m["nowcast"] = "direction-outlook-v2.1", {"weight": round(float(c[0]), 4), "hours": round(float(c[1]), 3)}
    m["evaluation"]["nowcast"] = {"december": score(c, december, m["error_quantiles"]), "fitted_on_december": back.round(3).tolist(), "november_by_that_fit": score(back, november, m["error_quantiles"])}
    O.MODEL.write_text(json.dumps(m, indent=1) + "\n")
    print(json.dumps({"nowcast": m["nowcast"], **m["evaluation"]["nowcast"]}))


if __name__ == "__main__":
    command, folder = sys.argv[1], Path(sys.argv[2])
    {"runs": runs, "ensemble": ensemble}[command](folder, sys.argv[3], int(sys.argv[4])) if command in ("runs", "ensemble") else {"train": train, "spread": spread, "near": near}[command](folder)
