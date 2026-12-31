"""Live operating direction: what DFS reports (via UNH) next to what ADS-B shows at the runways.

The two stay separate fields. ``reported`` is the public UNH page (source: DFS), polled at most
every UNH_MAX_AGE_S. ``observed`` is derived from take-offs and landings on the parallel runways
seen in ADS-B tracks over the last WINDOW; RWY 18 (departures only, southbound) says nothing about
07/25 and is not counted. Too few or mixed movements give no observed direction, never a guess.
"""
from datetime import datetime, timedelta
import json
from pathlib import Path
import threading
import time

from .domain import UTC, iso

UNH_MAX_AGE_S = 180
WINDOW = timedelta(minutes=30)
MIN_MOVEMENTS = 3
MIN_SHARE = 0.8

_unh = {"at": 0.0, "value": None, "error": None}
_lock = threading.Lock()


def _parse(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def observed_direction(events, aircraft, now):
    """07/25 from runway movements in the last WINDOW: events, plus aircraft at a runway right now.
    One aircraft counts once. Returns counts and a direction only with enough agreeing movements."""
    seen = {}
    for event in events:
        if now - _parse(event["seen_at"]) <= WINDOW and str(event.get("runway", ""))[:2] in ("07", "25"):
            seen.setdefault(event.get("hex"), (event["runway"][:2], event["kind"]))
    for row in aircraft:
        obs = row.get("runway_observation") or {}
        if obs.get("movement") in ("landing", "departure") and str(obs.get("runway", ""))[:2] in ("07", "25"):
            seen.setdefault(row.get("hex"), (obs["runway"][:2], obs["movement"]))
    counts = {"07": 0, "25": 0}
    for direction, _ in seen.values():
        counts[direction] += 1
    total = sum(counts.values())
    leader = max(counts, key=counts.get)
    if total < MIN_MOVEMENTS:
        status, direction = "too_few_movements", None
    elif counts[leader] / total < MIN_SHARE:
        status, direction = "mixed", None
    else:
        status, direction = "observed", leader
    return {"direction": direction, "status": status, "counts": counts, "movements": total,
            "window_minutes": int(WINDOW.total_seconds() // 60), "min_movements": MIN_MOVEMENTS,
            "min_share": MIN_SHARE, "basis": "adsb_runway_movements_07_25"}


def reported_direction(data_dir, fetch, now):
    """UNH current state, cached; a failed poll keeps the last value and says so."""
    from .sources import UNH_URL, parse_unh
    with _lock:  # wall clock: the monotonic one stands still while a serverless instance is paused, and an old value would pass as new
        if _unh["value"] is None or time.time() - _unh["at"] >= UNH_MAX_AGE_S:
            try:
                value = parse_unh(fetch(UNH_URL), iso(now))
                previous = _unh["value"]
                _unh.update(at=time.time(), value=value, error=None)
                if previous is None or (previous["operating_direction"], previous["since"]) != (value["operating_direction"], value["since"]):
                    try:  # keep a small log of reported states; read-only hosts simply skip it
                        with (Path(data_dir) / "operations-snapshots.jsonl").open("a") as log:
                            log.write(json.dumps(value) + "\n")
                    except OSError:
                        pass
            except (OSError, ValueError, UnicodeDecodeError) as exc:
                _unh.update(at=time.time(), error=str(exc)[:200])
        value = dict(_unh["value"]) if _unh["value"] else None
        if value:
            value["status"] = "stale" if _unh["error"] else "live"
        return value, _unh["error"]


def snapshot(data_dir, fetch, aircraft_snapshot, now=None):
    now = now or datetime.now(UTC)
    reported, error = reported_direction(data_dir, fetch, now)
    source = aircraft_snapshot.get("source", {})
    observed = observed_direction(aircraft_snapshot.get("runway_events") or [], aircraft_snapshot.get("aircraft") or [], now)
    if source.get("status") != "available":
        observed.update(direction=None, status="adsb_unavailable")
    observed["events_since"] = aircraft_snapshot.get("runway_events_since")
    r, o = (reported or {}).get("operating_direction"), observed["direction"]
    return {"schema_version": "operations-live-0.1", "generated_at": iso(now),
            "reported": reported, "reported_error": error, "observed": observed,
            "agreement": "unknown" if not (r and o) else "agree" if r == o else "differ",
            "limitations": ["reported is the public UNH page (source DFS), polled at most every 3 minutes.",
                            "observed counts take-offs and landings on 07L/25R, 07C/25C and 07R/25L seen in ADS-B "
                            "within 30 minutes; RWY 18 is not counted. Fewer than 3 movements or under 80 % "
                            "in one direction gives no observed direction.",
                            "The movement log only covers time this server was polled; coverage is volunteer-fed."]}
