"""Outlook for the operating direction (07/25) at Frankfurt over 4 days, hour by hour.

ECMWF wind is mapped to the airport station. A logistic model then gives the chance that 07 is in use in an hour, from that wind,
the direction in use when the run came out and how far the 51 runs of the ECMWF ensemble lie apart in that hour: the further apart,
the closer the chance moves to 50 % and the wider the wind range. The wind measured in the last hour corrects the next hours, where it
also narrows the range; this fades within half a day. Without the ensemble an earlier model takes over that knows the
lead time only. It is an outlook and raises no alert: the tested warning for the next 24 hours stays in direction_change.py.

Built and evaluated by scripts/direction_outlook_model.py, limits in docs/direction-outlook.md.
"""
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
from statistics import fmean, stdev
import urllib.error
import urllib.request

from .direction_change import HOUR, iso, operating, tailwind, _unix

MODEL = Path(__file__).with_name("models") / "direction-outlook-v2.json"
WITHOUT_ENSEMBLE = MODEL.with_name("direction-outlook-v1.json")
BUCKET = "https://openmeteo.s3.amazonaws.com/"  # Open-Meteo's open data on AWS: ECMWF runs as published, no daily request limit
ECMWF = "data_run/ecmwf_ifs025/"
CELL = 560, 754  # 50.00 N, 8.50 E in the 0.25 degree grid
ENSEMBLE = "data_run/ecmwf_ifs_europe_ensemble/"  # hourly, 9 km, 51 runs; 00 and 06 UTC only
ENSEMBLE_GRID, ENSEMBLE_CELL = (1, 157257, 51), 67435  # O1280 grid, rows from north to south: 50.02 N, 8.64 E, 5 km from the airport
KT, HORIZON_H, KEEP_S, KEEP_ENSEMBLE_S = 1.943844, 96, 14 * HOUR, 26 * HOUR
RUN_EVERY_S, MEASURED_KEEP_S = 6 * HOUR, 1.5 * HOUR


@lru_cache(maxsize=2)
def load(path=MODEL):
    return json.loads(path.read_text())


class Ranges:
    """The part of a file system that omfiles needs, over HTTP range requests."""
    async_impl = False

    def _get(self, path, headers, method="GET"):
        request = urllib.request.Request(BUCKET + path, headers=headers, method=method)
        try:
            return urllib.request.urlopen(request, timeout=10)
        except urllib.error.HTTPError:
            raise
        except OSError:  # a reset connection, seen in 2 of 356 archived runs
            return urllib.request.urlopen(request, timeout=10)

    def size(self, path):
        with self._get(path, {}, "HEAD") as r:
            return int(r.headers["Content-Length"])

    def cat_file(self, path, start=None, end=None, **_):
        with self._get(path, {"Range": f"bytes={start}-{end - 1}"}) as r:
            return r.read()
    _size, _cat_file = size, cat_file


def _json(path):
    with urllib.request.urlopen(BUCKET + path, timeout=10) as r:
        return json.load(r)


def read_run(path):
    """One ECMWF run at the airport's grid cell: {run, published, times, u, v}, wind in m/s."""
    import omfiles
    import numpy as np
    meta, out = _json(path + "meta.json"), []
    for c in "uv":
        reader = omfiles.OmFileReader.from_fsspec(Ranges(), path + f"wind_{c}_component_10m.om")
        if tuple(reader.shape[:2]) != (721, 1440):
            raise ValueError("ECMWF grid has changed")
        out.append(np.array(reader[CELL[0], CELL[1], :]).ravel().tolist())
    return {"run": meta["reference_time"], "published": meta["created_at"], "times": meta["valid_times"], "u": out[0], "v": out[1]}


def fetch(known=None):
    """The newest published run, or `known` if it still is the newest."""
    run = _json(ECMWF + "latest.json")["reference_time"]
    if known and known["run"] == run:
        return known
    try:
        return read_run(f"{ECMWF}{run[:4]}/{run[5:7]}/{run[8:10]}/{run[11:13]}{run[14:16]}Z/")
    except (ImportError, RuntimeError) as exc:  # omfiles missing, or its own reading error
        raise ValueError(f"ECMWF run not readable: {exc}") from exc


def _folder(base, t):
    run = iso(t)
    return f"{base}{run[:4]}/{run[5:7]}/{run[8:10]}/{run[11:13]}{run[14:16]}Z/"


def fetch_previous(run, known=None):
    """The run before `run` with the ensemble that was the newest then: {run, single, ensemble}. Read from the archive, as a new server has no memory."""
    t = _unix(run["run"]) - RUN_EVERY_S
    if known and known["run"] == iso(t):
        return known
    try:  # ensemble runs exist for 00 and 06 UTC
        return {"run": iso(t), "single": read_run(_folder(ECMWF, t)), "ensemble": read_ensemble(_folder(ENSEMBLE, min(t, t // (24 * HOUR) * 24 * HOUR + RUN_EVERY_S)))}
    except (ImportError, RuntimeError) as exc:
        raise ValueError(f"previous ECMWF run not readable: {exc}") from exc


def read_ensemble(path):
    """One ensemble run at the airport: {run, published, hours: {hour start: (mean, spread) of the tailwind on 25 in kt}}."""
    import omfiles
    import numpy as np
    meta = _json(path + "meta.json")

    def part(job):  # members are stored one by one; reading them side by side saves most of the waiting
        component, first = job
        reader = omfiles.OmFileReader.from_fsspec(Ranges(), path + f"wind_{component}_component_10m.om")
        if tuple(reader.shape[:3]) != ENSEMBLE_GRID:
            raise ValueError("ECMWF ensemble grid has changed")
        members = slice(first, min(first + 17, ENSEMBLE_GRID[2]))
        return np.array(reader[0, ENSEMBLE_CELL, members, :]).reshape(members.stop - first, -1)
    with ThreadPoolExecutor(6) as pool:
        parts = list(pool.map(part, [(c, k) for c in "uv" for k in (0, 17, 34)]))
    u, v = np.concatenate(parts[:3]).tolist(), np.concatenate(parts[3:]).tolist()
    return {"run": meta["reference_time"], "published": meta["created_at"], "hours": spread([hourly({"times": meta["valid_times"], "u": a, "v": b}) for a, b in zip(u, v)])}


def spread(members):
    """{hour start: (mean, standard deviation)} over the hours that every member has."""
    return {t: (fmean(w), stdev(w)) for t in members[0] if all(t in m for m in members) for w in [[m[t] for m in members]]}


def fetch_ensemble(known=None):
    """The newest published ensemble run, or `known` if it still is the newest."""
    run = _json(ENSEMBLE + "latest.json")["reference_time"]
    if known and known["run"] == run:
        return known
    try:
        return read_ensemble(f"{ENSEMBLE}{run[:4]}/{run[5:7]}/{run[8:10]}/{run[11:13]}{run[14:16]}Z/")
    except (ImportError, RuntimeError) as exc:
        raise ValueError(f"ECMWF ensemble not readable: {exc}") from exc


def hourly(run):
    """{hour start: tailwind on 25 in kt, mean of the hour} from the 3-hourly wind components."""
    points = [(_unix(t), u * KT, v * KT) for t, u, v in zip(run["times"], run["u"], run["v"]) if math.isfinite(u) and math.isfinite(v)]
    at = {}
    for (t, u, v), (t2, u2, v2) in zip(points, points[1:]):
        for k in range(round((t2 - t) / HOUR) + 1):
            f = k * HOUR / (t2 - t)
            a, b = u + (u2 - u) * f, v + (v2 - v) * f
            at[t + k * HOUR] = tailwind(math.hypot(a, b), math.degrees(math.atan2(-a, -b)) % 360)
    return {t: (w + at[t + HOUR]) / 2 for t, w in at.items() if t + HOUR in at}


def features(wind, t, lead_h, direction):
    """Wind now and over the last 6 hours, each also growing weaker with lead time; the direction in use fades over a day."""
    past = [wind[t - HOUR * k] for k in range(7) if t - HOUR * k in wind]
    now, before, far = wind[t], sum(past) / len(past), lead_h / HORIZON_H
    return [now, before, now * far, before * far, (1 if direction == "07" else -1) * math.exp(-lead_h / 24)]


def blend(wind, ensemble):
    """{hour start: (wind, its mean over the last 6 hours, spread)}, the wind midway between the single run and the ensemble mean."""
    middle = {t: (w + ensemble[t][0]) / 2 for t, w in wind.items() if t in ensemble}
    out = {}
    for t, w in middle.items():
        past = [middle[t - HOUR * k] for k in range(7) if t - HOUR * k in middle]
        out[t] = w, fmean(past), ensemble[t][1]
    return out


def judge(model, now, before, spread_kt, lead_h, direction):
    """Log odds that 07 is in use. Runs that lie apart pull the wind's say towards even."""
    intercept, wind, wind6, held, soft = model["coefficients"]
    return (intercept + wind * now + wind6 * before) / math.sqrt(1 + (soft * spread_kt) ** 2) + held * (1 if direction == "07" else -1) * math.exp(-lead_h / 24)


def miss(model, mixed, station, now):
    """How far the forecast is off right now: (measured minus forecast tailwind in kt over the last hour of readings, time of the last one), or None."""
    past = [(t, tailwind(speed, side)) for t, speed, side in station or [] if t <= now]
    latest = max((t for t, _ in past), default=0)
    pairs = [(w, mixed[hour][0]) for t, w in past if t > latest - HOUR for hour in [(t - 1) // HOUR * HOUR] if hour in mixed]  # a reading covers the 10 minutes before it
    if now - latest > MEASURED_KEEP_S or len(pairs) < 4:
        return None
    slope, offset = model["calibration"]
    return fmean(w - slope * f - offset for w, f in pairs), latest


def build(run, direction, now, ensemble=None, station=None):
    """Hours from now to 96 h after publication. `direction` is the one in use now, `station` the latest [(time, kt, degrees)]; tailwinds are for 25."""
    wind, published, out = hourly(run), _unix(run["published"]), []
    hours = [t for t in sorted(wind) if t + HOUR > now and (t - published) / HOUR < HORIZON_H]
    mixed = blend(wind, ensemble["hours"]) if ensemble else {}
    with_spread = bool(hours) and all(t in mixed for t in hours)  # one model for the whole chart, so that no step appears in it
    model = load() if with_spread else load(WITHOUT_ENSEMBLE)
    slope, offset = model["calibration"]
    off = miss(model, mixed, station, now) if with_spread else None
    for t in hours:
        lead = max(0.0, (t - published) / HOUR)
        if with_spread:
            wind_now, before, apart = mixed[t]
            weight = model["nowcast"]["weight"] * math.exp(-max(0.0, t - off[1]) / HOUR / model["nowcast"]["hours"]) if off else 0.0  # how much of the present miss is still there
            wind_now += weight * off[0] / slope if off else 0.0
            middle, z = slope * wind_now + offset, judge(model, wind_now, before, apart, lead, direction)
            scale = math.hypot(model["error_kt"][0], model["error_kt"][1] * apart) * math.sqrt(1 - weight ** 2)
        else:
            middle, scale = slope * wind[t] + offset, model["error_kt"][0] + model["error_kt"][1] * lead / HORIZON_H
            z = model["intercept"] + sum(c * v for c, v in zip(model["coefficients"], features(wind, t, lead, direction)))
        low80, low50, high50, high80 = (round(middle + scale * q, 1) for q in model["error_quantiles"])
        out.append({"from": iso(t), "operating": operating(t), "chance_07": round(1 / (1 + math.exp(-max(-60, min(60, z)))), 3) if operating(t) else None,
                    "tailwind_25_kt": round(middle, 1), "range_80_kt": [low80, high80], "range_50_kt": [low50, high50], "lead_day": min(4, int(lead // 24) + 1)})
    return {"run": run["run"], "published_at": run["published"], "ensemble_run": ensemble["run"] if with_spread else None, "measured_until": iso(off[1]) if off else None, "model": model["version"], "horizon_hours": HORIZON_H,
            "hours": out, "tested": model["evaluation"]["by_day"]} if out else None


def compare(outlook, previous, direction, now, station=None):
    """Adds the chance of the run before to every hour, and as `shift` the hour that moved most, if only 1 run in 5 moves any hour that far."""
    outlook["previous"] = None
    if not previous or _unix(outlook["run"]) - _unix(previous["run"]) != RUN_EVERY_S:
        return outlook
    old = build(previous["single"], direction, now, previous["ensemble"], station)  # same direction and measurements: only the weather moves the chance
    if not old or old["model"] != outlook["model"] or not outlook["ensemble_run"]:
        return outlook
    tested = load()["evaluation"]
    before, usual, best = {h["from"]: h["chance_07"] for h in old["hours"]}, {d["day"]: d["nine_of_ten_within"] * tested["named_from"] for d in tested["run_to_run"]}, None
    for h in outlook["hours"]:
        h["previous_chance_07"] = before.get(h["from"])
        if h["chance_07"] is None or h["previous_chance_07"] is None:
            continue
        moved = abs(h["chance_07"] - h["previous_chance_07"]) / usual[h["lead_day"]]
        if moved > 1 and (best is None or moved > best[0]):
            best = moved, {"from": h["from"], "chance_07": h["chance_07"], "previous_chance_07": h["previous_chance_07"]}
    outlook["previous"] = {"run": old["run"], "shift": best and best[1]}
    return outlook
