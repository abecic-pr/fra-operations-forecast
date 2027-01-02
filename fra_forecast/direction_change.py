"""Probability and time of the next change of the operating direction (07/25) at Frankfurt.

A logistic model gives, for every hour, the chance that the direction in use is given up, from the
tailwind on that direction. It was learned from recorded landings and take-offs. The forecast wind is
first mapped to the airport station, corrected with the last hour of measurements, and then run with
recorded forecast errors, so the result carries the uncertainty of the weather forecast.

Built and evaluated by scripts/direction_change_model.py, limits in docs/direction-change-model.md.
"""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

MODEL = Path(__file__).with_name("models") / "direction-change-v1.json"
BERLIN = ZoneInfo("Europe/Berlin")
HOUR = 3600
AXIS = math.radians(250)
EVALUATION = MODEL.with_name("direction-change-v1-evaluation.json")
ALERT = 0.7  # chosen on October 2026, before the test period was scored


@lru_cache(maxsize=1)
def load(path=MODEL):
    return json.loads(Path(path).read_text())


def tailwind(speed, wind_from):
    """Tailwind in kt while 25 is in use; negative is headwind. For 07 the sign flips."""
    return -speed * math.cos(math.radians(wind_from) - AXIS)


def crosswind(speed, wind_from):
    return speed * math.sin(math.radians(wind_from) - AXIS)


def operating(t):
    """Night closure 23:00-05:00 local time: no movement shows the direction."""
    return 5 <= datetime.fromtimestamp(t, BERLIN).hour < 23


def features(wind, hour, direction, night):
    """`wind` maps an hour start to (tailwind on 25, crosswind), both means over that hour."""
    near = [wind.get(hour + HOUR * k) for k in (-1, 0, 1, 2)]
    if near[1] is None:
        return None
    near = [w if w is not None else near[1] for w in near]
    a = [w[0] if direction == "25" else -w[0] for w in near]
    now, ahead, on07 = (a[0] + a[1]) / 2, (a[2] + a[3]) / 2, float(direction == "07")
    return [now, ahead, max(now, 0) * max(ahead, 0) / 4, on07, on07 * now, float(night), float(night) * now, near[1][1]]


def chance(model, x):
    z = model["intercept"] + sum(c * v for c, v in zip(model["coefficients"], x))
    return 1 / (1 + math.exp(-max(-60, min(60, z))))


def tipping_point(model, direction):
    """Steady tailwind in kt from which the direction is more likely than not given up within the hour."""
    return next((k / 10 for k in range(-50, 151) if chance(model, [k / 10, k / 10, max(k, 0) ** 2 / 400, float(direction == "07"), k / 10 * (direction == "07"), 0, 0, 3]) >= .5), None)


def calibrated(model, series):
    """[(time, speed_kt, from_deg)] hourly forecast -> [(time, tailwind on 25, crosswind)] at the station."""
    (a, b), (c, d) = model["calibration"]
    return [(t, a * tailwind(s, f) + b, c * crosswind(s, f) + d) for t, s, f in series
            if s is not None and f is not None and math.isfinite(s) and math.isfinite(f)]


def _at(points, t):
    if t <= points[0][0]:
        return points[0][1]
    for p, q in zip(points, points[1:]):
        if p[0] <= t <= q[0]:
            return p[1] + (q[1] - p[1]) * (t - p[0]) / (q[0] - p[0])
    return points[-1][1]


def recent_error(points, observations, now, delay=1200):
    """Forecast minus station over the last hour that was available at `now` (10-minute means)."""
    last = math.floor((now - delay) / 600) * 600
    w = [(t, tailwind(s, f)) for t, s, f in observations if last - 3000 <= t <= last and t >= points[0][0] - 1800]
    return _at(points, sum(t for t, _ in w) / len(w)) - sum(v for _, v in w) / len(w) if len(w) >= 3 else 0.0


def forecast(series, observations, direction, last_movement, now, hours=24, model=None):
    """First change of `direction` after `now`. Times are Unix seconds, wind in kt. None without usable wind."""
    model = model or load()
    points = calibrated(model, series)
    if len(points) < 2 or direction not in ("07", "25"):
        return None
    base, error, tau = math.floor(now / HOUR) * HOUR, recent_error(points, observations, now), model["error_decay_h"]
    mean = {p[0]: ((p[1] + q[1]) / 2, abs(p[2] + q[2]) / 2) for p, q in zip(points, points[1:]) if q[0] - p[0] == HOUR}
    paths = []
    for path in model["error_paths_kt"]:
        paths.append({t: (w[0] - error * math.exp(-max(0, t - base) / HOUR / tau) - path[int(min(len(path) - 1, max(0, (t - base) // HOUR)))], w[1])
                      for t, w in mean.items()})
    stay, seen, out = [1.0] * len(paths), last_movement, []
    for t in (base + HOUR * k for k in range(hours)):
        if t not in mean or not operating(t):
            continue
        night, seen, total = t - seen > 2 * HOUR, t + HOUR, 0.0
        for i, wind in enumerate(paths):
            p = chance(model, features(wind, t, direction, night))
            total += stay[i] * p
            stay[i] *= 1 - p
        out.append((t, total / len(paths)))
    if not out:
        return None
    probability = sum(p for _, p in out)

    def quantile(q):
        s = 0.0
        for t, p in out:
            s += p
            if s >= q * probability:
                return t
        return out[-1][0]
    return {"to": "07" if direction == "25" else "25", "probability": probability, "alert": probability >= ALERT,
            "by_hour": out, "from": max(quantile(.1), now), "middle": max(quantile(.5), now), "until": quantile(.9) + HOUR,
            "tailwind_kt": {t: w[0] - error * math.exp(-max(0, t - base) / HOUR / tau) for t, w in mean.items()},
            "range_kt": {t: _range([wind[t][0] for wind in paths]) for t in mean}}


def _range(values):
    """The middle 80 % of the error paths. In the test period it held 72 % of the measured hours."""
    v = sorted(values)
    return v[int(.1 * len(v))], v[max(0, math.ceil(.9 * len(v)) - 1)]


# ---- live snapshot for /api/direction-change

GRID_POINT = 50.03798, 8.562265  # the ICON-D2 point the calibration belongs to
NATIVE_CELL, NATIVE_CELLS = 278383, 542040  # the same point in the native grid of the archived runs
FRESH_S, ENSEMBLE_FRESH_S, RETRY_S, WIND_KEEP_S = 600, 1800, 60, 3 * HOUR
PAST_H = 6  # hours shown before now, with the forecast as it stood at their start
MEMBERS = [""] + [f"_member{i:02d}" for i in range(1, 20)]
_lock = threading.Lock()
_wind = {"at": None, "tried": None, "series": None, "error": None}
_ensemble = {"at": None, "tried": None, "members": None, "error": None}
_outlook = {"at": None, "tried": None, "run": None, "error": None}
_spread = {"at": None, "tried": None, "run": None, "error": None}
_before = {"at": None, "tried": None, "run": None, "error": None}
_earlier = {"at": None, "tried": None, "run": None, "error": None}
_station = {"at": None, "tried": None, "rows": [], "error": None}


def _unix(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp()


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hourly(client, source, url):
    query = {"latitude": GRID_POINT[0], "longitude": GRID_POINT[1], "hourly": "wind_speed_10m,wind_direction_10m", "models": "icon_d2",
             "wind_speed_unit": "kn", "timezone": "UTC", "past_hours": 6, "forecast_hours": 30}
    data, _ = client.json(source, url + "?" + urlencode(query))
    if abs(data["latitude"] - GRID_POINT[0]) > .005 or abs(data["longitude"] - GRID_POINT[1]) > .005 or data["hourly_units"]["wind_speed_10m"] != "kn":
        raise ValueError("Wind forecast is for another point or unit than the calibration")
    return data["hourly"]


def _series(h, member=""):
    series = [(_unix(t), s, d) for t, s, d in zip(h["time"], h["wind_speed_10m" + member], h["wind_direction_10m" + member]) if s is not None and d is not None]
    if len(series) < 12:
        raise ValueError("Wind forecast is too short")
    return series


def fetch_wind(client):
    return _series(_hourly(client, "forecast_direction_change", "https://api.open-meteo.com/v1/forecast"))


def read_archived(path):
    """[(time, kt, degrees)] of one ICON-D2 run at the same grid point, from Open-Meteo's open data on AWS, which has no request limit."""
    import omfiles
    from .direction_outlook import KT, Ranges, _json
    wind = []
    for c in "uv":
        reader = omfiles.OmFileReader.from_fsspec(Ranges(), f"{path}wind_{c}_component_10m.om")
        if tuple(reader.shape[:2]) != (1, NATIVE_CELLS):
            raise ValueError("ICON-D2 grid has changed")
        wind.append([float(v) for v in reader[0, NATIVE_CELL, :].ravel()])
    return [(_unix(t), math.hypot(u, v) * KT, math.degrees(math.atan2(-u, -v)) % 360) for t, u, v in zip(_json(path + "meta.json")["valid_times"], *wind) if math.isfinite(u) and math.isfinite(v)]


def fetch_earlier(now, known=None):
    """The ICON-D2 run that was the newest one published PAST_H hours before the current hour: {run, published, series}."""
    from . import direction_outlook as archive
    moment = (math.floor(now / HOUR) - PAST_H) * HOUR
    try:
        for back in range(4):  # a run comes every 3 hours and is published 70 to 160 minutes after its start
            start = (moment // (3 * HOUR) - back) * 3 * HOUR
            if known and known["run"] == iso(start):
                return known
            path = archive._folder("data_run/dwd_icon_d2_native/", start)
            try:
                published = archive._json(path + "meta.json")["created_at"]
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                continue  # this run is missing in the archive
            if _unix(published) <= moment:
                return {"run": iso(start), "published": published, "series": read_archived(path)}
    except (ImportError, RuntimeError) as exc:  # omfiles missing, or its own reading error
        raise ValueError(f"Earlier ICON-D2 run not readable: {exc}") from exc
    raise ValueError("No archived run for the past hours")


def fetch_ensemble(client):
    """The 20 runs of ICON-D2-EPS at the same grid point."""
    h = _hourly(client, "forecast_direction_change_ensemble", "https://ensemble-api.open-meteo.com/v1/ensemble")
    return [_series(h, m) for m in MEMBERS]


def ensemble(members, station, direction, now, model):
    """Each run alone, calibrated like the single forecast and without added error: {runs, to_change, tailwind_kt: {t: [kt on 25]}}.
    The runs lie too close together to be a probability: over 3 days in Dec 2026 they held 56 % of the measured hours, the error paths 72 % in their test."""
    alone = {**model, "error_paths_kt": [[0.0]]}
    runs = [z for m in members if (z := forecast(m, station, direction, last_closing(now), now, model=alone))]
    if len(runs) < len(members):
        return None
    hours = set.intersection(*(set(z["tailwind_kt"]) for z in runs))
    return {"runs": len(runs), "to_change": sum(z["probability"] >= .5 for z in runs), "tailwind_kt": {t: [z["tailwind_kt"][t] for z in runs] for t in hours}}


def fetch_station(client, now):
    from .sources import dwd_observations
    day = datetime.fromtimestamp(now, timezone.utc)
    rows = dwd_observations(client, day - timedelta(hours=10), day + timedelta(minutes=1))
    rows = [(_unix(r["valid_time"]), r["wind_speed_kt"], r["wind_from_deg_true"]) for r in rows
            if r.get("wind_speed_kt") is not None and r.get("wind_from_deg_true") is not None and str(r.get("wind_quality_code")) in {"2", "3"}]
    if not rows:  # the reader skips a missing file of the current day without an error
        raise ValueError("No station wind of the last 10 hours")
    return rows


def _keep_fresh(store, key, fetch, now, every=FRESH_S):
    """Refreshes a source every 10 minutes (the ensemble every 30); a failure keeps the last value with its age and is retried after a minute."""
    if (store["at"] is None or now - store["at"] >= every) and (store["tried"] is None or now - store["tried"] >= RETRY_S):
        store["tried"] = now
        try:
            store[key] = fetch()
            store.update(at=now, error=None)
        except (OSError, ValueError, KeyError) as exc:
            store["error"] = str(exc)[:200]


def last_closing(now):
    """Start of the night closure `now` lies in, or `now` during operating hours."""
    t = now
    while not operating(t):
        t -= 600
    return t


def build(series, station, direction, now, model=None, members=None, earlier=None):
    """The payload for one moment. Tailwinds count for the direction in use. `earlier` is the run that was current PAST_H hours ago."""
    model = model or load()
    z = forecast(series, station, direction, last_closing(now), now, model=model)
    if z is None:
        return None
    runs = ensemble(members, station, direction, now, model) if members else None
    sign, chances, cross = 1 if direction == "25" else -1, dict(z["by_hour"]), {}
    points = calibrated(model, series)
    for p, q in zip(points, points[1:]):
        cross[p[0]] = (p[2] + q[2]) / 2

    def vector(tail, side):
        return {"wind_speed_kt": round(math.hypot(tail, side), 1), "wind_from_deg_true": round(math.degrees(math.atan2(side, -tail)) + 250) % 360, "tailwind_kt": round(sign * tail, 1)}
    hours, first = [], math.floor(now / HOUR) * HOUR
    # the forecast as it stood then: that run, and only readings that had arrived by then
    then = first - PAST_H * HOUR
    old = forecast(earlier["series"], station, direction, last_closing(then), then, model=model) if earlier and _unix(earlier["published"]) <= then else None
    for t in (first + HOUR * k for k in range(-PAST_H, 24)):
        w = [(s, d) for at, s, d in station if t < at <= t + HOUR]
        seen = vector(sum(tailwind(*x) for x in w) / len(w), sum(crosswind(*x) for x in w) / len(w)) if len(w) >= 5 else None
        ahead = None
        if t >= first and t in z["tailwind_kt"]:
            low, high = sorted(sign * v for v in z["range_kt"][t])
            ahead = {**vector(z["tailwind_kt"][t], cross[t]), "low_kt": round(low, 1), "high_kt": round(high, 1),
                     "ensemble_kt": [round(sign * v, 1) for v in runs["tailwind_kt"][t]] if runs and t in runs["tailwind_kt"] else None}
        before = None
        if old and t < first and t in old["tailwind_kt"]:
            low, high = sorted(sign * v for v in old["range_kt"][t])
            before = {"tailwind_kt": round(sign * old["tailwind_kt"][t], 1), "low_kt": round(low, 1), "high_kt": round(high, 1)}
        hours.append({"from": iso(t), "operating": operating(t), "measured": seen, "earlier": before, "forecast": ahead, "change_probability": round(chances[t], 4) if t in chances else None})
    pairs = [(h["measured"]["tailwind_kt"], h["earlier"]) for h in hours if h["measured"] and h["earlier"]]
    past = {"forecast_at": iso(then), "run": earlier["run"], "hours": len(pairs), "off_kt": round(sum(abs(m - e["tailwind_kt"]) for m, e in pairs) / len(pairs), 1) if pairs else None,
            "inside": sum(e["low_kt"] <= m <= e["high_kt"] for m, e in pairs)} if old else None
    return {"to": z["to"], "earlier": past, "probability": round(z["probability"], 3), "alert": z["alert"], "from": iso(z["from"]), "middle": iso(z["middle"]), "until": iso(z["until"]),
            "ensemble": runs and {"runs": runs["runs"], "to_change": runs["to_change"]},
            "tipping_point_kt": tipping_point(model, direction), "hours": hours}


def snapshot(data_dir, operations, now=None, client=None):
    """/api/direction-change (direction-change-0.1) from an /api/operations-live snapshot."""
    from . import direction_outlook
    from .sources import SourceClient
    now = now or time.time()
    client = client or SourceClient(data_dir, timeout=10, attempts=1)
    with _lock, ThreadPoolExecutor(3) as beside:  # the downloads from the archive run beside the others
        def single_runs():
            _keep_fresh(_outlook, "run", lambda: direction_outlook.fetch(_outlook["run"]), now)
            if _outlook["run"]:
                _keep_fresh(_before, "run", lambda: direction_outlook.fetch_previous(_outlook["run"], _before["run"]), now)
        far, apart = beside.submit(single_runs), beside.submit(_keep_fresh, _spread, "run", lambda: direction_outlook.fetch_ensemble(_spread["run"]), now)
        past = beside.submit(_keep_fresh, _earlier, "run", lambda: fetch_earlier(now, _earlier["run"]), now)
        _keep_fresh(_wind, "series", lambda: fetch_wind(client), now)
        _keep_fresh(_station, "rows", lambda: fetch_station(client, now), now)
        _keep_fresh(_ensemble, "members", lambda: fetch_ensemble(client), now, ENSEMBLE_FRESH_S)
        far.result(), apart.result(), past.result()
        history = dict(_earlier)
        wind, station, members, far, apart, before = dict(_wind), dict(_station), dict(_ensemble), dict(_outlook), dict(_spread), dict(_before)
    reported, observed = operations.get("reported") or {}, operations.get("observed") or {}
    direction = reported.get("operating_direction") or observed.get("direction")
    usable = wind["series"] and now - wind["at"] <= WIND_KEEP_S
    recent = members["members"] if members["members"] and now - members["at"] <= WIND_KEEP_S else None
    result = build(wind["series"], station["rows"], direction, now, members=recent, earlier=history["run"]) if usable and direction else None
    reason = None if result else "Operating direction not known" if usable else "Wind forecast not available"
    runs = apart["run"] if apart["run"] and now - _unix(apart["run"]["published"]) <= direction_outlook.KEEP_ENSEMBLE_S else None
    outlook = direction_outlook.build(far["run"], direction, now, runs, station["rows"]) if far["run"] and direction and now - _unix(far["run"]["published"]) <= direction_outlook.KEEP_S else None
    outlook = outlook and direction_outlook.compare(outlook, before["run"], direction, now, station["rows"])
    latest = station["rows"][-1][0] if station["rows"] else None
    return {"schema_version": "direction-change-0.1", "generated_at": iso(now), "status": "available" if result else "unavailable", "reason": reason,
            "direction": direction, "direction_basis": "reported" if reported.get("operating_direction") else "adsb_movements" if direction else None, "direction_since": reported.get("since"),
            "horizon_hours": 24, "alert_from_probability": ALERT, "change": result, "outlook": outlook,
            "sources": {"wind_forecast": {"name": "DWD ICON-D2 through Open-Meteo", "fetched_at": wind["at"] and iso(wind["at"]), "error": wind["error"]},
                        "ensemble": {"name": "DWD ICON-D2-EPS, 20 runs, through Open-Meteo", "fetched_at": members["at"] and iso(members["at"]), "error": members["error"]},
                        "earlier": {"name": "DWD ICON-D2 run of that time through Open-Meteo on AWS", "run": history["run"] and history["run"]["run"], "published_at": history["run"] and history["run"]["published"], "error": history["error"]},
                        "outlook": {"name": "ECMWF IFS 0.25 degree through Open-Meteo on AWS", "published_at": far["run"] and far["run"]["published"], "error": far["error"]},
                        "outlook_ensemble": {"name": "ECMWF ensemble, 51 runs, through Open-Meteo on AWS", "published_at": apart["run"] and apart["run"]["published"], "error": apart["error"]},
                        "outlook_previous": {"name": "ECMWF run before, from the same archive", "run": before["run"] and before["run"]["run"], "error": before["error"]},
                        "station_wind": {"name": "DWD station 1420, 10-minute mean", "latest": latest and iso(latest), "error": station["error"]}},
            "model": {"version": load()["version"], "evaluation": json.loads(EVALUATION.read_text())},
            "limitations": ["Probability of the next change of the operating direction, learned from recorded landings and take-offs; not an official DFS forecast.",
                            "Better at whether than at when: the span held 17 of 18 tested changes and is 7 h wide in the middle.",
                            "Between 70 and 90 % the model was too sure in the test: 13 of 25.",
                            "The wind range held 72 % of the measured hours in the test.",
                            "The ensemble count is shown beside the probability and does not enter it: no archive exists to test it against past changes.",
                            "outlook: chance per hour that 07 is in use, up to 4 days ahead; it raises no alert and does not date a change. Its uncertainty comes from the 51 runs of the ECMWF ensemble. Tested on 55 days of one autumn and winter.",
                            "A change during the night closure is dated to the first hour of operation."]}

