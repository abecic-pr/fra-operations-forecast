"""Live aircraft positions around FRA from adsb.lol (open ADS-B data, ODbL), matched to the board.

Positions are observations. A board flight is attached when the ADS-B registration equals the
board's registration, or else when the callsign is exactly the flight number in ICAO form (for
example ``ETD124`` and ``EY 124``). The runway in ``runway_observation`` is read from the aircraft's
own ADS-B position and track (on the runway, on final or in the initial climb, aligned with it);
it is never inferred from the airport-wide operating direction or the schedule.
"""
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import threading
import math
import time

from .domain import UTC, iso

FRA = (50.0333, 8.5706)
RADIUS_NM = 60
URL = f"https://api.adsb.lol/v2/point/{FRA[0]}/{FRA[1]}/{RADIUS_NM}"
MAX_AGE_S = 60
# IATA → ICAO airline designators for the carriers on the FRA board (ICAO Doc 8585).
AIRLINES = {
    "LH": "DLH", "DE": "CFG", "EN": "DLA", "4Y": "OCN", "VL": "LHX", "OS": "AUA", "UA": "UAL", "SN": "BEL",
    "AF": "AFR", "KL": "KLM", "BA": "BAW", "OU": "CTN", "X3": "TUI", "XQ": "SXS", "SQ": "SIA", "EJU": "EJU",
    "SK": "SAS", "IB": "IBE", "DX": "DTR", "QR": "QTR", "EK": "UAE", "AC": "ACA", "LO": "LOT", "TK": "THY",
    "AI": "AIC", "PC": "PGT", "CA": "CCA", "AA": "AAL", "DL": "DAL", "A3": "AEE", "TP": "TAP", "VF": "TKJ",
    "UX": "AEA", "AY": "FIN", "NH": "ANA", "VN": "HVN", "TG": "THA", "EY": "ETD", "AT": "RAM", "JU": "ASL",
    "KC": "KZR", "RO": "ROT", "GF": "GFA", "CI": "CAL", "CX": "CPA", "LX": "SWR", "LG": "LGL", "FR": "RYR",
    "U2": "EZY", "W6": "WZZ", "EW": "EWG", "JL": "JAL", "KE": "KAL", "OZ": "AAR", "MS": "MSR", "ET": "ETH",
    "SV": "SVA", "WY": "OMA", "LY": "ELY", "AZ": "ITY", "BT": "BTI", "OK": "CSA", "FB": "LZB", "JP": "ADR",
    "HV": "TRA", "PS": "AUI", "SU": "AFL", "MU": "CES", "CZ": "CSN", "HU": "CHH", "AV": "AVA", "LA": "LAN",
    "G3": "GLO", "AD": "AZU", "ME": "MEA", "RJ": "RJA", "KU": "KAC", "UL": "ALK", "PK": "PIA", "BG": "BBC",
}

_cache = {"at": 0.0, "value": None}
_lock = threading.Lock()
# Airport box (runways, aprons, taxiways) and the near-airport limits for "FRA traffic".
FRA_BOX = (49.99, 50.065, 8.48, 8.61)
NEAR_NM, NEAR_FT = 25, 8000
# Runway log: take-offs and landings seen in this server instance (no collector, no storage).
EVENT_KEEP = timedelta(hours=3)
EVENT_REPEAT = timedelta(minutes=60)
_events = []
_ground = {}  # hex -> ground stay seen by this server instance
STAY_GAP, STAY_PARKED = timedelta(minutes=25), timedelta(hours=3)  # longest silence within one stay: anywhere, and at the same place


def _key(prefix, number):
    return prefix + str(int(number))


def _movement(flight):
    when = flight.get("estimated_at") or flight.get("scheduled_at")
    return {"id": flight["id"], "number": flight["number"], "operation": flight["operation"],
            "airport": flight.get("airport"), "gate": flight.get("gate"), "at": when, "time_basis": flight.get("time_basis")}


def registration_key(value):
    """'D-AIRY', 'DAIRY' and 'd-airy ' are the same aircraft."""
    key = re.sub(r"[^A-Z0-9]", "", str(value or "").upper())
    return key or None


def board_index(traffic):
    """Callsign and registration → board movements. Callsigns only for known airline designators."""
    index = {"callsign": {}, "registration": {}}
    for flight in (traffic or {}).get("flights", []):
        row = _movement(flight)
        reg = registration_key(flight.get("registration"))
        if reg:
            index["registration"].setdefault(reg, []).append(row)
        match = re.fullmatch(r"([A-Z0-9]{2,3}) ?0*(\d{1,4})", str(flight.get("number", "")).strip())
        if not match or match.group(1) not in AIRLINES:
            continue
        # Several days can repeat a flight number: keep the movement closest to now (resolved in match()).
        index["callsign"].setdefault(_key(AIRLINES[match.group(1)], match.group(2)), []).append(row)
    return index


def _time(row):
    return datetime.fromisoformat(row["at"].replace("Z", "+00:00")) if row.get("at") else None


# Board time window (minutes from now) in which a movement can belong to an aircraft in this state.
# Departed and landed flights leave the board, so an aircraft never matches a later rotation.
WINDOWS = {
    ("ground", "departure"): (-60, 240), ("ground", "landing"): (-90, 10),
    ("air", "landing"): (-60, 90), ("air", "departure"): (-90, 30),
}


def _nearest(rows, now, on_ground, movement):
    near = []
    for r in rows or []:
        at = _time(r)
        if at is None or (movement and r["operation"] != movement):
            continue
        low, high = WINDOWS[("ground" if on_ground else "air", r["operation"])]
        if timedelta(minutes=low) <= at - now <= timedelta(minutes=high):
            near.append(r)
    return min(near, key=lambda r: abs(_time(r) - now)) if near else None


def match(callsign, index, now, registration=None, movement=None, on_ground=False):
    """Board movement for an aircraft: registration first, then the exact callsign.

    One registration flies in and out again, so an aircraft that is clearly landing or departing
    (``movement``) only matches a movement of that kind, and only within its time window.
    """
    if "callsign" not in index:  # older single-level index
        index = {"callsign": index, "registration": {}}
    reg = registration_key(registration)
    by_reg = _nearest(index["registration"].get(reg), now, on_ground, movement) if reg else None
    if by_reg:
        return {**by_reg, "matched_by": "registration"}
    found = re.fullmatch(r"([A-Z]{3})0*(\d{1,4})", callsign or "")
    by_call = _nearest(index["callsign"].get(_key(found.group(1), found.group(2))), now, on_ground, movement) if found else None
    return {**by_call, "matched_by": "callsign"} if by_call else None


# Runway centre lines from OpenStreetMap (public/data/frankfurt-airport.geojson), west/north end first.
# Moving from the first end to the second uses the first designator.
RUNWAYS = [
    ("07L", "25R", (8.4970691, 50.0370487), (8.5337095, 50.0458210)),
    ("07C", "25C", (8.5346331, 50.0326125), (8.5869854, 50.0451254)),
    ("07R", "25L", (8.5341842, 50.0275454), (8.5865355, 50.0400544)),
    ("18", None, (8.5259368, 50.0341605), (8.5263057, 49.9984866)),
]
_LAT0 = math.radians(FRA[0])


def _xy(lon, lat):
    return ((lon - FRA[1]) * 111_320 * math.cos(_LAT0), (lat - FRA[0]) * 110_540)


def runway_observation(lat, lon, track, ground_speed, altitude, on_ground, vertical_rate, operation=None):
    """The runway an aircraft is using right now, from its own position and track, or None.

    Rolling on it (≥ 40 kt, aligned within 20°), on the extended centre line up to 15 km before it
    below 4,500 ft and not climbing, or up to 12 km beyond it below 6,000 ft and not descending.
    Among parallel runways the nearest centre line wins.
    """
    if track is None or ground_speed is None or ground_speed < 40:
        return None
    px, py = _xy(lon, lat)
    best = None
    for first, second, a, b in RUNWAYS:
        for start, end, name in ((a, b, first), (b, a, second)):
            if name is None:
                continue
            (sx, sy), (ex, ey) = _xy(*start), _xy(*end)
            length = math.hypot(ex - sx, ey - sy)
            ux, uy = (ex - sx) / length, (ey - sy) / length
            heading = math.degrees(math.atan2(ux, uy)) % 360
            if abs((track - heading + 180) % 360 - 180) > (20 if on_ground else 15):
                continue
            along, cross = (px - sx) * ux + (py - sy) * uy, abs((px - sx) * uy - (py - sy) * ux)
            alt = 0 if on_ground else altitude
            if -150 <= along <= length + 150 and cross <= 90 and (on_ground or (alt is not None and alt <= 1200)):
                movement = operation or ("departure" if (vertical_rate or 0) > 200 else "landing" if (vertical_rate or 0) < -200 else None)
                if on_ground:
                    phase = "takeoff_roll" if movement == "departure" else "landing_roll" if movement == "landing" else "on_runway"
                else:  # airborne over the runway: lift-off/climb or flare/short final
                    phase = "initial_climb" if movement == "departure" else "final_approach" if movement == "landing" else "on_runway"
            elif -15_000 <= along < -150 and cross <= 150 + 0.05 * -along and alt is not None and alt <= 4500 and (vertical_rate or 0) <= 500:
                movement, phase = "landing", "final_approach"
            elif length + 150 < along <= length + 12_000 and cross <= 200 + 0.08 * (along - length) and alt is not None and alt <= 6000 and (vertical_rate or 0) >= 0:
                movement, phase = "departure", "initial_climb"
            else:
                continue
            if best is None or cross < best[0]:
                best = (cross, {"runway": name, "phase": phase, "movement": movement, "basis": "adsb_position_and_track"})
    return best[1] if best else None


def next_departure(registration, index, now):
    """The next departure the board lists for this registration (up to an hour late, within 24 hours), or None."""
    rows = [r for r in index.get("registration", {}).get(registration_key(registration), []) if r["operation"] == "departure" and _time(r)
            and timedelta(minutes=-60) <= _time(r) - now <= timedelta(hours=24)]
    best = min(rows, key=_time, default=None)
    return best and {k: best.get(k) for k in ("id", "number", "airport", "at", "gate")}


def distance_nm(lat, lon, lat0=FRA[0], lon0=FRA[1]):
    dy = (lat - lat0) * 60
    dx = (lon - lon0) * 60 * math.cos(math.radians(FRA[0]))
    return math.hypot(dx, dy)


def fra_related(row):
    """Aircraft at or for FRA: on the airport, at a runway, on today's board, or low and near.
    Everything else (overflights, other airports) is airspace context."""
    lat, lon = row["latitude"], row["longitude"]
    if FRA_BOX[0] <= lat <= FRA_BOX[1] and FRA_BOX[2] <= lon <= FRA_BOX[3]:
        return True
    if row.get("runway_observation") or row.get("board_flight"):
        return True
    alt = 0 if row.get("on_ground") else row.get("altitude_ft")
    return alt is not None and alt <= NEAR_FT and row.get("distance_nm", 99) <= NEAR_NM and not row.get("on_ground")


def runway_event(row):
    """A take-off or landing seen at a runway, or None. Landings count from short final (≤ 1200 ft)."""
    seen = row.get("runway_observation") or {}
    phase, movement = seen.get("phase"), seen.get("movement")
    if movement == "departure" and phase in ("takeoff_roll", "initial_climb"):
        kind = "departure"
    elif movement == "landing" and (phase == "landing_roll" or (phase == "final_approach" and (row.get("altitude_ft") or 99_999) <= 1200)):
        kind = "landing"
    else:
        return None
    board = row.get("board_flight") or {}
    return {"hex": row.get("hex"), "kind": kind, "runway": seen["runway"], "phase": phase,
            "seen_at": row["observed_at"], "callsign": row.get("callsign"), "registration": row.get("registration"),
            "aircraft_type": row.get("aircraft_type"), "flight": board.get("number"), "airport": board.get("airport"),
            "board_at": board.get("at"), "basis": "adsb_position_and_track"}


def record_events(rows, events, now):
    """Adds new runway events to ``events`` (in place) and drops ones older than EVENT_KEEP.
    One event per aircraft and kind within EVENT_REPEAT. Returns the log, newest first."""
    cutoff = now - EVENT_KEEP
    events[:] = [e for e in events if datetime.fromisoformat(e["seen_at"].replace("Z", "+00:00")) >= cutoff]
    for row in rows:
        event = runway_event(row)
        if not event or not event["hex"]:
            continue
        at = datetime.fromisoformat(event["seen_at"].replace("Z", "+00:00"))
        if any(e["hex"] == event["hex"] and e["kind"] == event["kind"]
               and abs(datetime.fromisoformat(e["seen_at"].replace("Z", "+00:00")) - at) < EVENT_REPEAT for e in events):
            continue
        events.append(event)
    events.sort(key=lambda e: e["seen_at"], reverse=True)
    return list(events)


def track_ground(rows, ground, events, now):
    """Adds ground_since and ground_since_exact to every row on the ground, so that a console opened later shows the same clock.

    Exact means the landing was seen. Parked aircraft often switch the transponder off: after a silence of up to 3 hours at the
    same place (150 m) the stay goes on."""
    seen = lambda v: datetime.fromisoformat(v.replace("Z", "+00:00"))
    last = {}
    for e in events:
        if e["hex"] not in last or e["seen_at"] > last[e["hex"]]["seen_at"]:
            last[e["hex"]] = e
    for row in rows:
        old, at = ground.get(row["hex"]), seen(row["observed_at"])
        if not row["on_ground"]:
            if old and at >= old["last"]:
                del ground[row["hex"]]
            continue
        if old:
            gap, apart = at - old["last"], distance_nm(row["latitude"], row["longitude"], *old["place"]) * 1852
            if gap > STAY_PARKED or (gap > STAY_GAP and apart > 150):
                old = None
        old = old or {"since": at, "exact": False, "last": at, "place": None}
        event = last.get(row["hex"])
        if not old["exact"] and event and event["kind"] == "landing" and seen(event["seen_at"]) <= at:
            old.update(since=min(old["since"], seen(event["seen_at"])), exact=True)
        old.update(last=max(at, old["last"]), place=(row["latitude"], row["longitude"]))
        ground[row["hex"]] = old
        row["ground_since"], row["ground_since_exact"] = iso(old["since"]), old["exact"]
    for key in [k for k, v in ground.items() if now - v["last"] > STAY_PARKED]:
        del ground[key]


def parse(payload, fetched_at, index, now):
    """adsb.lol v2 response → aircraft-0.1 rows. Positions older than MAX_AGE_S are dropped."""
    observed_base = payload.get("now")
    base = datetime.fromtimestamp(observed_base / 1000, UTC) if isinstance(observed_base, (int, float)) else fetched_at
    rows = []
    for ac in payload.get("ac") or []:
        lat, lon, seen = ac.get("lat"), ac.get("lon"), ac.get("seen_pos")
        if not all(isinstance(v, (int, float)) for v in (lat, lon, seen)) or seen > MAX_AGE_S:
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if str(ac.get("category") or "").startswith("C"):  # surface vehicles and obstacles, not aircraft
            continue
        alt = ac.get("alt_baro")
        callsign = (ac.get("flight") or "").strip()
        callsign = callsign if re.fullmatch(r"[A-Z0-9-]+", callsign) else None  # an unset transponder sends "@@@@@@@@"
        track = ac.get("track") if isinstance(ac.get("track"), (int, float)) else ac.get("true_heading")
        rows.append({
            "hex": ac.get("hex"), "callsign": callsign, "registration": ac.get("r"), "aircraft_type": ac.get("t"),
            "latitude": round(lat, 5), "longitude": round(lon, 5),
            "altitude_ft": alt if isinstance(alt, (int, float)) else None, "on_ground": alt == "ground",
            "ground_speed_kt": ac.get("gs") if isinstance(ac.get("gs"), (int, float)) else None,
            "track_deg": round(track, 1) if isinstance(track, (int, float)) else None,
            "vertical_rate_fpm": ac.get("baro_rate") if isinstance(ac.get("baro_rate"), (int, float)) else None,
            "observed_at": iso(base - timedelta(seconds=seen)),
        })
        row = rows[-1]
        state = (row["track_deg"], row["ground_speed_kt"], row["altitude_ft"], row["on_ground"], row["vertical_rate_fpm"])
        seen_runway = runway_observation(lat, lon, *state)
        rate = row["vertical_rate_fpm"] or 0
        movement = (seen_runway or {}).get("movement") or (None if row["on_ground"] else "landing" if rate < -300 else "departure" if rate > 300 else None)
        row["board_flight"] = match(callsign, index, now, ac.get("r"), movement, row["on_ground"])
        row["runway_observation"] = runway_observation(lat, lon, *state, (row["board_flight"] or {}).get("operation")) if row["board_flight"] else seen_runway
        row["next_departure"] = next_departure(ac.get("r"), index, now) if row["on_ground"] else None
        row["distance_nm"] = round(distance_nm(lat, lon), 1)
        row["fra_related"] = fra_related(row)
    rows.sort(key=lambda r: (r["board_flight"] is None, r["callsign"] or "~"))
    return rows


def snapshot(data_dir, fetch, now=None, max_age=4, keep=30):
    """Cached live snapshot; fetch() returns the raw response bytes.

    adsb.lol sometimes answers HTTP 429. A failed fetch returns the last good snapshot, with its own time stamps, for up to keep seconds;
    after that the failure is reported and no aircraft are returned.
    """
    with _lock:
        if _cache["value"] is not None and time.monotonic() - _cache["at"] < max_age:
            return _cache["value"]
        now = now or datetime.now(UTC)
        try:
            traffic = json.loads((Path(data_dir) / "traffic.json").read_text())
        except (OSError, ValueError):
            traffic = None
        source = {"name": "adsb.lol", "url": URL, "licence": "ODbL 1.0", "fetched_at": iso(now)}
        try:
            rows = parse(json.loads(fetch(URL)), now, board_index(traffic), now)
            source["status"] = "available"
            events = record_events(rows, _events, now)
            track_ground(rows, _ground, events, now)
        except (OSError, ValueError) as exc:
            if max_age and _cache["value"] is not None and time.monotonic() - _cache["at"] < keep:
                return _cache["value"]
            rows, source["status"], source["error"] = [], "unavailable", str(exc)[:200]
            events = list(_events)
        value = {"schema_version": "aircraft-0.1", "generated_at": iso(now), "source": source,
                 "radius_nm": RADIUS_NM, "board_generated_at": (traffic or {}).get("generated_at"),
                 "aircraft": rows, "runway_events": events,
                 "runway_events_since": min((e["seen_at"] for e in events), default=None),
                 "limitations": ["ADS-B coverage is volunteer-fed and can miss aircraft.",
                                 "Board match by registration, else by exact callsign = flight number; aircraft without either stay unmatched.",
                                 "runway_observation is read from the aircraft's ADS-B position and track at that moment; it is not an assignment and is missing whenever coverage is.",
                                 "runway_events only covers the time this server instance was polled (while someone had the view open); it is not a complete movement log.",
                                 "ground_since is the landing seen by this server instance (ground_since_exact) or the first time it received the aircraft on the ground, which is then a minimum.",
                                 "fra_related: on the airport, at a runway, matched to the FRA board, or airborne within 25 NM below 8,000 ft."]}
        if source["status"] == "available":
            _cache.update(at=time.monotonic(), value=value)
        return value


def fetch_url(url, timeout=10):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "FRA-Hackathon/0.1 (public data research)"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read(5_000_000)
