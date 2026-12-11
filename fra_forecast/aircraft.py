"""Live aircraft positions around FRA from adsb.lol (open ADS-B data, ODbL), matched to the board by callsign.

Positions are observations, not runway assignments: nothing here infers a runway, a movement
time or a flight from a position. A board flight is attached only when the ADS-B callsign is
exactly the flight number in ICAO form (for example ``ETD124`` and ``EY 124``).
"""
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import threading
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


def _key(prefix, number):
    return prefix + str(int(number))


def board_index(traffic):
    """ICAO callsign → board flight, only for flights whose number has a known airline designator."""
    index = {}
    for flight in (traffic or {}).get("flights", []):
        match = re.fullmatch(r"([A-Z0-9]{2,3}) ?0*(\d{1,4})", str(flight.get("number", "")).strip())
        if not match or match.group(1) not in AIRLINES:
            continue
        key = _key(AIRLINES[match.group(1)], match.group(2))
        when = flight.get("estimated_at") or flight.get("scheduled_at")
        # Several days can repeat a flight number: keep the movement closest to now (resolved in match()).
        index.setdefault(key, []).append({"id": flight["id"], "number": flight["number"], "operation": flight["operation"],
                                          "airport": flight.get("airport"), "at": when,
                                          "time_basis": flight.get("time_basis")})
    return index


def match(callsign, index, now):
    found = re.fullmatch(r"([A-Z]{3})0*(\d{1,4})", callsign or "")
    if not found:
        return None
    rows = index.get(_key(found.group(1), found.group(2)))
    if not rows:
        return None
    # Only a movement within ±6 h of now can be this airborne or taxiing aircraft.
    near = [r for r in rows if r["at"] and abs(datetime.fromisoformat(r["at"].replace("Z", "+00:00")) - now) <= timedelta(hours=6)]
    return min(near, key=lambda r: abs(datetime.fromisoformat(r["at"].replace("Z", "+00:00")) - now)) if near else None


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
        alt = ac.get("alt_baro")
        callsign = (ac.get("flight") or "").strip() or None
        track = ac.get("track") if isinstance(ac.get("track"), (int, float)) else ac.get("true_heading")
        rows.append({
            "hex": ac.get("hex"), "callsign": callsign, "registration": ac.get("r"), "aircraft_type": ac.get("t"),
            "latitude": round(lat, 5), "longitude": round(lon, 5),
            "altitude_ft": alt if isinstance(alt, (int, float)) else None, "on_ground": alt == "ground",
            "ground_speed_kt": ac.get("gs") if isinstance(ac.get("gs"), (int, float)) else None,
            "track_deg": round(track, 1) if isinstance(track, (int, float)) else None,
            "vertical_rate_fpm": ac.get("baro_rate") if isinstance(ac.get("baro_rate"), (int, float)) else None,
            "observed_at": iso(base - timedelta(seconds=seen)),
            "board_flight": match(callsign, index, now),
        })
    rows.sort(key=lambda r: (r["board_flight"] is None, r["callsign"] or "~"))
    return rows


def snapshot(data_dir, fetch, now=None, max_age=10):
    """Cached live snapshot; fetch() returns the raw response bytes. Failures are reported, not hidden."""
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
        except (OSError, ValueError) as exc:
            rows, source["status"], source["error"] = [], "unavailable", str(exc)[:200]
        value = {"schema_version": "aircraft-0.1", "generated_at": iso(now), "source": source,
                 "radius_nm": RADIUS_NM, "board_generated_at": (traffic or {}).get("generated_at"),
                 "aircraft": rows,
                 "limitations": ["ADS-B coverage is volunteer-fed and can miss aircraft.",
                                 "Board match only by exact callsign = flight number; many Lufthansa callsigns differ and stay unmatched.",
                                 "Positions are not runway assignments."]}
        if source["status"] == "available":
            _cache.update(at=time.monotonic(), value=value)
        return value


def fetch_url(url, timeout=10):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "FRA-Hackathon/0.1 (public data research)"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read(5_000_000)
