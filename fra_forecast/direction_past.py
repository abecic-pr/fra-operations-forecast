"""The 4-day outlook as it stood on a past day, beside what was measured and flown since.

The forecast is rebuilt from the ECMWF runs that were published by then, so nothing later enters it. The model learned from November
2026, therefore only days from 1 December on are offered: earlier ones would look better than they are.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
import time
import urllib.error

from . import direction_outlook as outlook
from .direction_change import HOUR, iso, operating, tailwind, _unix

FIRST_DAY, AT_HOUR = "2026-12-01", 9  # by 09 UTC the 00 UTC runs are out
LOG = Path(__file__).with_name("models") / "direction-log.json"
MEASURED_KEEP_S = 600
_lock = threading.Lock()
_runs, _measured = {}, {"at": None, "hours": {}, "rows": []}
STATION_DELAY_S = 1200  # readings reach the open data server 10 to 20 minutes later


def newest(base, every_h, read, moment, keep_s):
    """The newest run of `base` that was published by `moment`, or None."""
    t = moment // (every_h * HOUR) * every_h * HOUR
    while moment - t <= keep_s + 12 * HOUR:
        if base != outlook.ENSEMBLE or t % (24 * HOUR) <= 6 * HOUR:  # ensemble runs exist for 00 and 06 UTC
            folder = outlook._folder(base, t)
            try:
                published = _unix(outlook._json(folder + "meta.json")["created_at"])
            except urllib.error.HTTPError as exc:
                if exc.code not in (403, 404):
                    raise
                published = None
            if published is not None and published <= moment:
                return read(folder) if moment - published <= keep_s else None
        t -= every_h * HOUR
    return None


def fetch_runs(moment):
    try:
        with ThreadPoolExecutor(2) as pool:
            single = pool.submit(newest, outlook.ECMWF, 6, outlook.read_run, moment, outlook.KEEP_S)
            ensemble = pool.submit(newest, outlook.ENSEMBLE, 6, outlook.read_ensemble, moment, outlook.KEEP_ENSEMBLE_S)
            return single.result(), ensemble.result()
    except (ImportError, RuntimeError) as exc:
        raise ValueError(f"archived ECMWF run not readable: {exc}") from exc


def fetch_measured(client, now):
    """({hour start: mean tailwind on 25 in kt}, [(time, kt, degrees)]) at DWD station 1420; an hour needs at least 4 of 6 checked readings."""
    from .sources import dwd_observations
    found, hours = dwd_observations(client, datetime.fromisoformat(FIRST_DAY).replace(tzinfo=timezone.utc), datetime.fromtimestamp(now, timezone.utc) + timedelta(minutes=1)), {}
    rows = [(_unix(r["valid_time"]), r["wind_speed_kt"], r["wind_from_deg_true"]) for r in found
            if r.get("wind_speed_kt") is not None and r.get("wind_from_deg_true") is not None and str(r.get("wind_quality_code")) in {"2", "3"}]
    for t, speed, side in rows:
        hours.setdefault((t - 1) // HOUR * HOUR, []).append(tailwind(speed, side))  # a reading covers the 10 minutes before it
    return {t: sum(w) / len(w) for t, w in hours.items() if len(w) >= 4}, rows


def direction_at(t, reported=None, log=None):
    """Direction in use at `t`: from recorded movements, after them from the reported one since it holds. None in between: nothing is guessed."""
    log = log or json.loads(LOG.read_text())
    if _unix(log["from"]) <= t <= _unix(log["until"]):
        return next((d for at, d in reversed(log["changes"]) if _unix(at) <= t), log["start"])
    if reported and reported.get("since") and t >= _unix(reported["since"]):
        return reported["operating_direction"]
    return None


def score(hours):
    """Forecast against measurement in the hours of operation that are over."""
    wind = [h for h in hours if h["operating"] and h["measured_25_kt"] is not None]
    flown = [h for h in hours if h["chance_07"] is not None and h["used"]]
    return {"wind_hours": len(wind), "wind_off_kt": round(sum(abs(h["measured_25_kt"] - h["tailwind_25_kt"]) for h in wind) / len(wind), 1) if wind else None,
            "inside_80": sum(h["range_80_kt"][0] <= h["measured_25_kt"] <= h["range_80_kt"][1] for h in wind),
            "direction_hours": len(flown), "direction_right": sum((h["chance_07"] >= .5) == (h["used"] == "07") for h in flown)}


def compose(single, ensemble, measured, reported, moment, now, station=()):
    direction = direction_at(moment, reported)
    if not direction:
        raise ValueError("The direction in use on that day was not recorded")
    o = outlook.build(single, direction, moment, ensemble, [r for r in station if moment - 3 * HOUR < r[0] <= moment - STATION_DELAY_S])
    if not o:
        raise ValueError("No forecast for that day")
    for h in o["hours"]:
        t = _unix(h["from"])
        h["measured_25_kt"] = round(measured[t], 1) if t in measured and t + HOUR <= now else None
        h["used"] = direction_at(t + HOUR - 1, reported) if h["operating"] and t + HOUR <= now else None
    return {"direction": direction, "outlook": o, "score": score(o["hours"])}


def snapshot(data_dir, date, operations, now=None, client=None):
    """/api/direction-past/YYYY-MM-DD (direction-past-0.1). Raises LookupError for a day that is not offered."""
    from .sources import SourceClient
    now = now or time.time()
    try:
        moment = _unix(datetime.strptime(date, "%Y-%m-%d").strftime("%Y-%m-%d")) + AT_HOUR * HOUR
    except (TypeError, ValueError):
        raise LookupError("date must be YYYY-MM-DD") from None
    if date < FIRST_DAY or moment + HOUR > now:
        raise LookupError(f"Days from {FIRST_DAY} until now, {AT_HOUR:02d}:00 UTC each")
    with _lock:
        runs = _runs.get(date) or fetch_runs(moment)
        if runs[0]:
            _runs[date] = runs
        if _measured["at"] is None or now - _measured["at"] >= MEASURED_KEEP_S:
            hours, rows = fetch_measured(client or SourceClient(data_dir, timeout=10, attempts=1), now)
            _measured.update(hours=hours, rows=rows, at=now)
        (single, ensemble), measured, station = runs, _measured["hours"], _measured["rows"]
    if not single:
        raise ValueError("No ECMWF run in the archive for that day")
    return {"schema_version": "direction-past-0.1", "generated_at": iso(now), "date": date, "forecast_at": iso(moment), "first_day": FIRST_DAY,
            **compose(single, ensemble, measured, operations.get("reported"), moment, now, station),
            "sources": {"forecast": "ECMWF IFS and ECMWF ensemble through Open-Meteo on AWS, runs published by forecast_at", "measured_wind": "DWD station 1420, 10-minute mean, hourly average",
                        "used": "adsb.lol movements (ODbL 1.0) until 25 Dec 2026, then the direction reported by UNH (DFS)"}}
