"""Builds and evaluates the direction-change model (fra_forecast/direction_change.py). Needs numpy and scikit-learn;
`runs` needs omfiles and `coordinates.om` of the ICON-D2 native grid from the same bucket in WORK.

  python3 scripts/direction_change_model.py days     WORK 2026.12.22 …      movements on the parallel runways, one adsb.lol day each
  python3 scripts/direction_change_model.py runs     WORK 2026-10-03 84     archived ICON-D2 runs (Open-Meteo on AWS), 84 days
  python3 scripts/direction_change_model.py train    WORK                   Apr-Sep measured wind, October forecasts -> model file
  python3 scripts/direction_change_model.py evaluate WORK                   scores 1 Nov to 25 Dec 2026

WORK also needs the DWD 10-minute wind of station 1420 (`produkt_zehn_min_ff_*_01420.txt`, opendata.dwd.de).
A day streams about 3.5 GB and keeps some 700 movements. Direction = recorded landings and take-offs on the
three parallel runways, never runway 18 and never a published status.
"""
import bisect
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
import glob
import gzip
import json
import math
from multiprocessing import Pool
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fra_forecast import direction_change as D  # noqa: E402
from fra_forecast.domain import DirectionState  # noqa: E402

UTC, KT = timezone.utc, 1.94384
BUCKET, ICON = "https://openmeteo.s3.amazonaws.com/", "dwd_icon_d2_native"
K, C, LAT, LON = 111320., math.cos(math.radians(50.03)), 50.0333, 8.5706
stamp = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=UTC).timestamp()
TRAIN, SELECT, TEST, END = (stamp(d + "T00:00") for d in ("2026-04-01", "2026-10-03", "2026-11-01", "2026-12-26"))


def xy(lat, lon):
    return (lon - LON) * K * C, (lat - LAT) * K


# ---- recorded movements

def runways():
    """Parallel runways, west end first."""
    out = {}
    for f in json.loads((ROOT / "public/data/frankfurt-airport.geojson").read_text())["features"]:
        ref, g = f["properties"].get("ref"), f["geometry"]
        if g["type"] == "LineString" and ref in ("07L/25R", "07C/25C", "07R/25L"):
            out[ref] = sorted(xy(c[1], c[0]) for c in (g["coordinates"][0], g["coordinates"][-1]))
    return out


def points(raw):
    """readsb heatmap file -> hex, time, lat, lon, altitude ft (-1 on the ground), speed kt near the airport."""
    a = np.frombuffer(raw[:len(raw) // 16 * 16], dtype=np.dtype([("h", "<u4"), ("la", "<i4"), ("lo", "<i4"), ("alt", "<i2"), ("gs", "<i2")]))
    m = np.flatnonzero(a["h"] == 0x0e7f7c9d)
    if not len(m):
        return None
    t = a["la"][m].astype("i8").astype("f8") * 4294967.296 + a["lo"][m].astype("u4").astype("f8") / 1000
    k = np.searchsorted(m, np.arange(len(a)), side="right") - 1
    ok = (k >= 0) & (a["la"] > 49850000) & (a["la"] < 50220000) & (a["lo"] > 8200000) & (a["lo"] < 8950000) & (a["h"] != 0x0e7f7c9d) & (a["alt"] < 200)
    b = a[ok]
    return np.c_[b["h"] & 0x1ffffff, t[k[ok]], b["la"] / 1e6, b["lo"] / 1e6, np.where(b["alt"] == -123, -1, b["alt"].astype("i4") * 25), b["gs"] / 10.]


def movements(P, rw):
    """[time, a|d, 07|25, runway] for aircraft lined up with a parallel runway, below 2,600 ft."""
    out, P = [], P[np.lexsort((P[:, 1], P[:, 0]))]
    for h in np.unique(P[:, 0]):
        q, last = P[P[:, 0] == h], None
        for a, b in zip(q[:-1], q[1:]):
            dt, (x1, y1), (x2, y2) = b[1] - a[1], xy(a[2], a[3]), xy(b[2], b[3])
            if not 5 < dt < 95 or math.hypot(x2 - x1, y2 - y1) / dt < 45 or min(a[4], b[4]) > 2600:
                continue
            track = math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360
            od = "07" if abs(track - 70) < 9 else "25" if abs(track - 250) < 9 else None
            best = None
            for ref, ((ax, ay), (bx, by)) in rw.items() if od else ():
                L = math.hypot(bx - ax, by - ay)
                ux, uy = (bx - ax) / L, (by - ay) / L
                side = max(abs((x - ax) * uy - (y - ay) * ux) for x, y in ((x1, y1), (x2, y2)))
                along = (x2 - ax) * ux + (y2 - ay) * uy
                if side < 170 and -9000 < along < L + 9000 and (best is None or side < best[0]):
                    best = side, ref, along if od == "07" else L - along
            if not best:
                continue
            kind = "a" if best[2] < 800 else "d" if b[4] >= 0 and best[2] > 2500 and b[4] > a[4] else None
            if kind and not (last and last[1:3] == [kind, od] and b[1] - last[0] < 900):
                last = [b[1], kind, od, best[1]]
                out.append(last)
            elif kind == "a" and last:
                last[0] = b[1]
    return sorted(out)


def day(job):
    work, date = job
    target = Path(work) / f"{date}.json"
    if target.exists():
        return date, "exists"
    tag = f"v{date}-planes-readsb-prod-0"
    url = f"https://github.com/adsblol/globe_history_2026/releases/download/{tag}/{tag}.tar."
    curl = subprocess.Popen(["bash", "-c", f'curl -sSLf --retry 3 "{url}aa"; curl -sSLf --retry 3 "{url}ab"'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=1 << 20)
    found, n = [], 0
    try:
        with tarfile.open(fileobj=curl.stdout, mode="r|", bufsize=1 << 20) as tar:
            for m in tar:
                if "/heatmap/" in m.name and m.isfile():
                    raw = tar.extractfile(m).read()
                    p, n = points(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw), n + 1
                    if p is not None:
                        found.append(p)
                    if n == 48:
                        break
    except (tarfile.ReadError, OSError, EOFError):
        pass
    curl.kill()
    curl.wait()
    if n < 40:
        return date, f"skipped, only {n} of 48 files"
    mv = movements(np.concatenate(found), runways())
    target.write_text(json.dumps({"files": n, "mv": mv}))
    return date, len(mv)


def label(m):
    """(time, direction) per movement and the changes. A change needs 4 of the next 5 movements and
    80 % of the next 40 minutes in the new direction. `night`: no movement for 3 h before it."""
    changes, state = [], []
    cur = max(("25", "07"), key=lambda d: sum(x[1] == d for x in m[:9]))
    for i, (t, d) in enumerate(m):
        if d != cur and i + 5 < len(m) and sum(x[1] == d for x in m[i:i + 5]) >= 4:
            w = [x[1] for x in m[i:i + 40] if x[0] - t <= 2400]
            if len(w) >= 5 and sum(z == d for z in w) >= .8 * len(w):
                changes.append({"t": t, "frm": cur, "to": d, "night": t - m[i - 1][0] > 3 * 3600})
                cur = d
        state.append((t, cur))
    return state, changes


# ---- archived forecast runs

class Ranges:
    """The part of a file system that omfiles needs, over HTTP range requests."""
    async_impl = False

    def _get(self, path, headers, method="GET"):
        for k in range(4):
            try:
                return urllib.request.urlopen(urllib.request.Request(BUCKET + path, headers=headers, method=method), timeout=25)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise
                time.sleep(1 + k)
        raise OSError(path)

    def size(self, path):
        return int(self._get(path, {}, "HEAD").headers["Content-Length"])

    def cat_file(self, path, start=None, end=None, **_):
        return self._get(path, {"Range": f"bytes={start}-{end - 1}"}).read()
    _size, _cat_file = size, cat_file


def run_wind(job):
    n, t = job
    import omfiles
    path, name = f"data_run/{ICON}/{t:%Y/%m/%d/%H%M}Z/", f"{t:%Y-%m-%dT%H:%M}"
    try:
        meta = json.load(urllib.request.urlopen(BUCKET + path + "meta.json", timeout=25))
        u, v = (np.array(omfiles.OmFileReader.from_fsspec(Ranges(), path + f"wind_{c}_component_10m.om")[0, n, :]).ravel().tolist() for c in "uv")
        return {"run": name, "created": meta["created_at"], "times": meta["valid_times"], "u": u, "v": v}
    except (OSError, RuntimeError) as e:
        return {"run": name, "error": repr(e)[:120]}


def fetch_runs(work, first, days):
    import omfiles
    grid = omfiles.OmFileReader.from_path(str(work / "coordinates.om"))
    lat, lon = (np.array(grid.get_child_by_name(c)[0, :]).ravel() for c in ("lat", "lon"))
    n = int((((lat - LAT) * 111.) ** 2 + ((lon - LON) * 71.5) ** 2).argmin())
    start = datetime.fromisoformat(first)
    with ProcessPoolExecutor(12) as pool:
        out = list(pool.map(run_wind, [(n, start + timedelta(hours=3 * i)) for i in range(8 * days)]))
    (work / "runs.json").write_text(json.dumps([r for r in out if "error" not in r]))
    print(len(out), "runs,", [r for r in out if "error" in r])


# ---- training and scores

class Data:
    def __init__(self, work):
        rows = []
        for f in sorted(glob.glob(str(work / "2026.*.json"))):
            rows += [(x[0], x[2]) for x in json.load(open(f))["mv"]]
        self.state_, self.changes = label(sorted(rows))
        self.times = [s[0] for s in self.state_]
        self.obs = {}
        for line in next(work.glob("produkt_zehn_min_ff_*_01420.txt")).read_text().splitlines()[1:]:
            p = [x.strip() for x in line.split(";")]
            if p[1] >= "202603" and float(p[3]) >= 0 and float(p[4]) >= 0:
                self.obs[datetime.strptime(p[1], "%Y%m%d%H%M").replace(tzinfo=UTC).timestamp()] = float(p[3]) * KT, float(p[4])
        self.obs_list = sorted((t, *w) for t, w in self.obs.items())
        self.obs_times = [o[0] for o in self.obs_list]
        self.runs = []
        for r in json.loads((work / "runs.json").read_text()):
            u, v = np.array(r["u"]) * KT, np.array(r["v"]) * KT
            series = [(stamp(t), float(s), float(d)) for t, s, d in zip(r["times"], np.hypot(u, v), np.degrees(np.arctan2(-u, -v)) % 360) if np.isfinite(s)]
            self.runs.append({"run": r["run"], "pub": stamp(r["created"]), "series": series})
        self.runs.sort(key=lambda r: r["pub"])

    def state(self, t):
        i = bisect.bisect_right(self.times, t) - 1
        return self.state_[i] if i >= 0 else None

    def hour(self, t):
        v = [self.obs[t + 600 * k] for k in range(1, 7) if t + 600 * k in self.obs]
        return (np.mean([D.tailwind(*x) for x in v]), np.mean([abs(D.crosswind(*x)) for x in v])) if len(v) >= 4 else None

    def recent(self, now):
        return self.obs_list[bisect.bisect_left(self.obs_times, now - 9000):bisect.bisect_left(self.obs_times, now)]

    def issues(self, a, b):
        return [r for r in self.runs if a <= r["pub"] < b]


def train(work):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    data, X, y = Data(work), [], []
    for t in np.arange(TRAIN, SELECT, 3600.):
        a, b = data.state(t), data.state(t + 3600)
        moved = bisect.bisect_left(data.times, t + 3600) - bisect.bisect_left(data.times, t)
        if a and moved >= 4 and t - a[0] < 9 * 3600:
            wind = {t + 3600 * k: w for k in (-1, 0, 1, 2) if (w := data.hour(t + 3600 * k))}
            x = D.features(wind, t, a[1], t - a[0] > 2 * 3600)
            if x:
                X.append(x)
                y.append(int(b[1] != a[1]))
    scale, fit = make_pipeline(StandardScaler(), LogisticRegression(C=1, max_iter=2000)).fit(X, y)
    coef, october = fit.coef_[0] / scale.scale_, data.issues(SELECT, TEST)
    F, O = [], []
    for r in october:
        for t, s, d in r["series"][1:25]:
            w = [data.obs[t + 600 * k] for k in (-2, -1, 0, 1, 2, 3) if t + 600 * k in data.obs]
            if len(w) > 3:
                F.append((D.tailwind(s, d), D.crosswind(s, d)))
                O.append((np.mean([D.tailwind(*x) for x in w]), np.mean([D.crosswind(*x) for x in w])))
    F, O = np.array(F), np.array(O)
    model = {"calibration": [np.polyfit(F[:, i], O[:, i], 1).round(4).tolist() for i in (0, 1)]}

    def errors(tau):
        out = []
        for r in october:
            p, base = D.calibrated(model, r["series"]), math.floor(r["pub"] / 3600) * 3600
            e, mean = D.recent_error(p, data.recent(r["pub"]), r["pub"]), {a[0]: (a[1] + b[1]) / 2 for a, b in zip(p, p[1:])}
            out.append([mean[t] - e * math.exp(-k / tau) - o[0] if (t := base + 3600 * k) in mean and (o := data.hour(t)) else np.nan for k in range(40)])
        return np.array(out)
    tau = min((.01, 2, 4, 8, 16), key=lambda q: np.nanmean(errors(q)[:, :12] ** 2))
    E = errors(tau)
    E = E[np.isfinite(E[:, :30]).all(1)]
    E = E[np.random.default_rng(1).permutation(len(E))[:60]]
    model.update(version="direction-change-v1", features=["tailwind now", "tailwind next 2 h", "both", "on 07", "on 07 x tailwind", "after night", "after night x tailwind", "crosswind"],
                 coefficients=coef.tolist(), intercept=float(fit.intercept_[0] - (coef * scale.mean_).sum()), error_decay_h=tau,
                 error_paths_kt=np.where(np.isfinite(E), E, 0).round(2).tolist(),
                 trained_on={"hours": len(y), "changes": int(sum(y)), "from": "2026-04-01", "to": "2026-10-02", "forecast_calibration": "2026-10-03 to 2026-10-31"},
                 sources=["adsb.lol globe_history (ODbL 1.0)", "DWD station 1420, 10-minute wind", "DWD ICON-D2 through Open-Meteo (CC BY 4.0)"])
    D.MODEL.write_text(json.dumps(model, separators=(",", ":")) + "\n")
    print(len(y), "hours,", sum(y), "changes, calibration", model["calibration"], "decay", tau)


def rule(series, now, direction):
    """The challenge's wind rule on the same run, the reference to beat."""
    s = DirectionState(direction=direction)
    for t, speed, wind_from in series:
        if now - 3540 <= t <= now + 86400:
            w = {"valid_time": datetime.fromtimestamp(t, UTC).isoformat(), "wind_speed_kt": speed, "wind_from_deg_true": wind_from, "wind_gust_kt": None}
            if s.step(w, 60)["operating_direction"] != direction:
                return max(t, now)


def evaluate(work):
    data, rows = Data(work), []
    cal = json.loads(D.MODEL.read_text())
    for r in data.issues(TEST, END):
        now, (t, cur) = r["pub"], data.state(r["pub"])
        z = D.forecast(r["series"], data.recent(now), cur, t, now, model=cal)
        station = [(p[0], math.hypot(p[1], p[2]), (math.degrees(math.atan2(p[2], -p[1])) + 250) % 360) for p in D.calibrated(cal, r["series"])]
        rows.append((now, cur, z, rule(station, now, cur), next((c["t"] for c in data.changes if c["t"] > now), None)))
    # false = no change within 24 h, plus the 3 h width of the warning
    alerts = {"model": [x for x in rows if x[2]["alert"]], "rule": [x for x in rows if x[3]]}
    out = {k: {"alerts": len(v), "false": sum(not (x[4] and x[4] <= x[0] + 27 * 3600) for x in v)} for k, v in alerts.items()}
    done = [(x[2]["probability"], bool(x[3]), bool(x[4] and x[4] <= x[0] + 86400)) for x in rows if x[0] < END - 86400]
    p, q, y = (np.array(c, float) for c in zip(*done))
    out["brier_24h"] = {"model": round(float(np.mean((p - y) ** 2)), 4), "rule": round(float(np.mean((q - y) ** 2)), 4), "always_the_mean": round(float(y.mean() * (1 - y.mean())), 4)}
    out["reliability_24h"] = [{"from": a, "to": min(b, 1), "forecasts": int(m.sum()), "changed": int(y[m].sum())} for a, b in ((0, .1), (.1, .3), (.3, .7), (.7, .9), (.9, 1.01)) if (m := (p >= a) & (p < b)).any()]
    cases, widths, span, three = 0, [], 0, 0
    for c in data.changes:
        early = [x for x in rows if c["t"] - 15 * 3600 < x[0] <= c["t"] - 3 * 3600 and x[1] == c["frm"]]
        if c["t"] < TEST or not early:
            continue
        before = data.times[bisect.bisect_left(data.times, c["t"]) - 1] if c["night"] else c["t"]  # unseen during the night
        z, ref = early[-1][2], early[-1][3]
        cases += 1
        widths.append((z["until"] - z["from"]) / 3600)
        span += z["alert"] and z["from"] <= c["t"] + 60 and z["until"] >= before - 60
        three += bool(ref and ref <= c["t"] + 60 and ref + 3 * 3600 >= before - 60)
    out["changes_3h_ahead"] = {"scored": cases, "all": sum(c["t"] >= TEST for c in data.changes), "inside_model_span": int(span), "median_span_h": round(float(np.median(widths)), 1), "inside_rule_3h": three}
    out["forecasts"] = len(rows)
    D.MODEL.with_name("direction-change-v1-evaluation.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    command, folder = sys.argv[1], Path(sys.argv[2])
    if command == "days":
        with Pool(min(4, os.cpu_count())) as pool:
            for r in pool.imap_unordered(day, [(folder, d) for d in sys.argv[3:]]):
                print(*r, flush=True)
    elif command == "runs":
        fetch_runs(folder, sys.argv[3], int(sys.argv[4]))
    else:
        {"train": train, "evaluate": evaluate}[command](folder)
