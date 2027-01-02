"""Winter-service context for the next 48 h: snow fields, DWD radar cells and a rule baseline.

User-requested extension (Philipp, 11 Dec 2026); not part of the challenge PDF.
Everything here is provisional:
- The service levels come from a hand-written rule (`RULESET`), not from Fraport's
  definitions and not from a trained model. Probabilities stay null: no ensemble
  and no Fraport winter-service labels are connected.
- Radar cells come from the DWD RADVOR RV composite (observed precipitation plus a
  2 h nowcast). Radar does not see precipitation type; the type shown for a cell is
  the airport's forecast wet-bulb temperature, flagged as such.
- Each refresh appends model inputs to winter/features.jsonl so a model can be
  trained once real labels exist. No labels are created here.
"""

from datetime import datetime, timedelta
import io
import json
import math
from pathlib import Path
import re
import tarfile
from urllib.parse import urlencode

from .domain import UTC, iso, number, parse_time
from .sources import LAT, LON, write_json

RULESET = "winter_rules_v0_provisional"
LEVELS = ("none", "leicht", "mittel", "schwer")
ORDER_LEAD_HOURS = 8  # the winter service must be ordered at least 8 h ahead (Philipp)
ORDER_LEVEL = "mittel"
SNOW_FIELDS = ("temperature_2m,dew_point_2m,precipitation,snowfall,snow_depth,freezing_level_height,weather_code,"
               "temperature_850hPa,temperature_925hPa,soil_temperature_0cm,cloud_cover")
SNOW_UNITS = {"temperature_2m": "°C", "dew_point_2m": "°C", "precipitation": "mm", "snowfall": "cm",
              "snow_depth": "m", "freezing_level_height": "m", "temperature_850hPa": "°C",
              "temperature_925hPa": "°C", "soil_temperature_0cm": "°C", "cloud_cover": "%"}
RADAR_DIR = "https://opendata.dwd.de/weather/radar/composite/rv/"
RY_DIR = "https://opendata.dwd.de/weather/radar/radolan/ry/"
FRA = (50.0333, 8.5706)  # airport reference point; DWD station 01420 is 4 km west
RADIUS_KM = 250  # no longer a cut-off: cells cover the whole composite
POOL_KM = 4
TIMELINE_CELLS = 60
RAIN_MM_H = 0.1  # lowest rate counted as a precipitation cell
FREEZING_CODES = {56, 57, 66, 67}


# --- Snow forecast (Open-Meteo, ICON seamless: D2 then EU) ---------------------------------

def wet_bulb(temp, dew):
    """Stull (2011) wet-bulb temperature from air temperature and dew point, both °C."""
    if temp is None or dew is None:
        return None
    rh = 100 * math.exp(17.625 * dew / (243.04 + dew)) / math.exp(17.625 * temp / (243.04 + temp))
    rh = min(100.0, max(5.0, rh))
    value = (temp * math.atan(0.151977 * math.sqrt(rh + 8.313659)) + math.atan(temp + rh)
             - math.atan(rh - 1.676331) + 0.00391838 * rh ** 1.5 * math.atan(0.023101 * rh) - 4.686035)
    return round(min(temp, value), 2)


def parse_snow_forecast(data, meta):
    series, units = data.get("hourly", {}), data.get("hourly_units", {})
    for field, unit in SNOW_UNITS.items():
        if field in series and units.get(field) != unit:
            raise ValueError(f"Unexpected unit for {field}: {units.get(field)}")
    rows = []
    for i, stamp in enumerate(series.get("time", [])):
        value = lambda name: number(series.get(name, [None] * (i + 1))[i]) if i < len(series.get(name, [])) else None
        temp, dew = value("temperature_2m"), value("dew_point_2m")
        code = value("weather_code")
        rows.append({"valid_time": iso(parse_time(stamp + "Z" if not stamp.endswith("Z") else stamp)),
                     "source": "open_meteo", "model": "icon_seamless", "fetched_at": meta["fetched_at"],
                     "available_at": meta["fetched_at"], "availability_basis": "retrieved_live",
                     "temperature_c": temp, "dew_point_c": dew, "wet_bulb_c": wet_bulb(temp, dew),
                     "precipitation_mm": value("precipitation"), "snowfall_cm": value("snowfall"),
                     "snow_depth_m": value("snow_depth"), "freezing_level_m": value("freezing_level_height"),
                     "weather_code": int(code) if code is not None else None, "cloud_cover_pct": value("cloud_cover"),
                     # Vertical profile (warm layer aloft → freezing rain) and ground surface temperature (ice, frost).
                     "t850_c": value("temperature_850hPa"), "t925_c": value("temperature_925hPa"),
                     "surface_temp_c": value("soil_temperature_0cm")})
    return rows


def snow_forecast(client):
    params = {"latitude": LAT, "longitude": LON, "hourly": SNOW_FIELDS, "models": "icon_seamless",
              "forecast_hours": 50, "timezone": "UTC"}
    data, meta = client.json("forecast_snow", "https://api.open-meteo.com/v1/forecast?" + urlencode(params))
    return parse_snow_forecast(data, meta)


# --- Rule baseline ---------------------------------------------------------------------------

def warm_layer(row):
    """A layer above 0 °C aloft (925 or 850 hPa) over a surface at or below 0 °C: snow melts and refreezes on contact."""
    aloft = [t for t in (row.get("t925_c"), row.get("t850_c")) if t is not None]
    surface = row.get("surface_temp_c") if row.get("surface_temp_c") is not None else row.get("temperature_c")
    return bool(aloft) and max(aloft) > 0.5 and surface is not None and surface <= 0


def precip_type(row):
    precip, wet, code = row.get("precipitation_mm"), row.get("wet_bulb_c"), row.get("weather_code")
    if code in FREEZING_CODES:
        return "freezing"
    if (precip or 0) >= 0.05 and warm_layer(row) and (row.get("temperature_c") or 9) <= 1:
        return "freezing"
    if (row.get("snowfall_cm") or 0) > 0 and (precip or 0) > 0:
        return "snow" if wet is None or wet <= 0.5 else "mixed"
    if precip is None or precip < 0.05:
        return None
    if wet is None:
        return "unknown"
    if wet <= 0.5:
        return "snow"
    if wet <= 1.5:
        return "mixed"
    return "freezing" if (row.get("temperature_c") or 9) < 0 else "rain"


def service_level(row):
    """Hand-written provisional rule; thresholds are placeholders until Fraport defines the levels."""
    temp, dew, precip = row.get("temperature_c"), row.get("dew_point_c"), row.get("precipitation_mm") or 0
    snow, depth = row.get("snowfall_cm") or 0, row.get("snow_depth_m") or 0
    if temp is None and row.get("precipitation_mm") is None:
        return "unknown", ["forecast_unavailable"]
    kind = precip_type(row)
    reasons = []
    if kind == "freezing":
        reasons.append("freezing_precipitation")
    if snow >= 1.0:
        reasons.append("heavy_snowfall")
    if reasons:
        return "schwer", reasons
    if snow >= 0.3 or (kind in ("snow", "mixed") and precip >= 0.5):
        return "mittel", ["moderate_snowfall"]
    if kind in ("snow", "mixed"):
        reasons.append("light_snowfall_or_sleet")
    if temp is not None and temp <= 0.5 and precip >= 0.05 and kind not in ("snow", "mixed"):
        reasons.append("precipitation_near_freezing")
    if temp is not None and dew is not None and temp <= 0 and temp - dew <= 1.0:
        reasons.append("frost_or_ice_risk")
    if depth >= 0.01 and temp is not None and temp <= 1:
        reasons.append("lying_snow")
    surface = row.get("surface_temp_c")
    if surface is not None and surface <= 0 and dew is not None and dew >= surface:
        reasons.append("hoar_frost_on_surface")  # moisture deposits on a surface below 0 °C and below the dew point
    if surface is not None and surface <= 0 and precip >= 0.05 and kind not in ("snow", "mixed", "freezing"):
        reasons.append("refreezing_wet_surface")
    return ("leicht", reasons) if reasons else ("none", [])


def order_decision(hours, now):
    target = LEVELS.index(ORDER_LEVEL)
    if not hours or all(h["level"] == "unknown" for h in hours):
        return {"status": "unknown", "level": None, "event_start": None, "order_by": None, "hours_left": None}
    start = next((h for h in hours if h["level"] in LEVELS and LEVELS.index(h["level"]) >= target), None)
    if start is None:
        return {"status": "no_order_needed", "level": None, "event_start": None, "order_by": None, "hours_left": None,
                "basis": f"no hour reaches '{ORDER_LEVEL}' within the forecast"}
    begin = parse_time(start["valid_time"])
    event = [h for h in hours if parse_time(h["valid_time"]) >= begin]
    peak = max((h["level"] for h in event[:12] if h["level"] in LEVELS), key=LEVELS.index)
    order_by = begin - timedelta(hours=ORDER_LEAD_HOURS)
    left = (order_by - now).total_seconds() / 3600
    return {"status": "order_by" if left > 0 else "too_late", "level": peak, "event_start": iso(begin),
            "order_by": iso(order_by), "hours_left": round(left, 1),
            "basis": f"first hour at or above '{ORDER_LEVEL}' minus {ORDER_LEAD_HOURS} h lead time; rule baseline"}


# --- DWD radar (RADVOR RV composite, HDF5, 1 km polar stereographic) --------------------------

A, B = 6378137.0, 6356752.3142451802
E = math.sqrt(1 - (B / A) ** 2)
LAT_TS, LON_0, X_0, Y_0 = math.radians(60), math.radians(10), 543196.83521776402, 3622588.8619310022


def _t(phi):
    s = math.sin(phi)
    return math.tan(math.pi / 4 - phi / 2) / ((1 - E * s) / (1 + E * s)) ** (E / 2)


_MC = math.cos(LAT_TS) / math.sqrt(1 - (E * math.sin(LAT_TS)) ** 2)
_TC = _t(LAT_TS)


def to_grid(lat, lon):
    """Projected metres (x east, y north) on the DE1200 grid; (0, 0) is the centre of the top-left pixel."""
    rho = A * _MC * _t(math.radians(lat)) / _TC
    lam = math.radians(lon) - LON_0
    return X_0 + rho * math.sin(lam), Y_0 - rho * math.cos(lam)


def from_grid(x, y):
    dx, dy = x - X_0, y - Y_0
    t = math.hypot(dx, dy) * _TC / (A * _MC)
    phi = math.pi / 2 - 2 * math.atan(t)
    for _ in range(8):
        s = math.sin(phi)
        phi = math.pi / 2 - 2 * math.atan(t * ((1 - E * s) / (1 + E * s)) ** (E / 2))
    return round(math.degrees(phi), 4), round(math.degrees(LON_0 + math.atan2(dx, -dy)), 4)


def _hull(points):
    points = sorted(set(points))
    if len(points) < 3:
        return points
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _inside(point, polygon):
    x, y, inside = point[0], point[1], False
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _compass(degrees):
    return ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"][round(degrees % 360 / 22.5) % 16]


def read_radar(tar_body):
    """Frames {minutes: rate mm/h array (rows north to south)} and the composite time."""
    import h5py
    import numpy as np
    frames, issued = {}, None
    with tarfile.open(fileobj=io.BytesIO(tar_body)) as archive:
        for member in archive.getmembers():
            match = re.search(r"_(\d{8})_(\d{4})_(\d{3})-hd5$", member.name)
            if not match:
                continue
            issued = datetime.strptime(match[1] + match[2], "%Y%m%d%H%M").replace(tzinfo=UTC)
            with h5py.File(io.BytesIO(archive.extractfile(member).read()), "r") as h5:
                what = h5["dataset1/data1/what"].attrs
                if what["quantity"].decode() != "ACRR" or h5["where"].attrs["xscale"] != 1000.0:
                    raise ValueError("Unexpected radar product")
                raw = h5["dataset1/data1/data"][()].astype("float64")
                rate = (raw * what["gain"] + what["offset"]) * 12  # 5-min accumulation -> mm/h
                rate[(raw == what["nodata"]) | (raw == what["undetect"])] = 0
                frames[int(match[3])] = np.clip(rate, 0, None)
    if 0 not in frames:
        raise ValueError("Radar archive has no analysis frame")
    return frames, issued


def radar_cells(frames, issued):
    import numpy as np
    rows, cols = frames[0].shape
    fx, fy = to_grid(*FRA)
    col0, row0 = int((fx + 500) // 1000), int((500 - fy) // 1000)
    phi = math.radians(FRA[0])
    scale = (A * _MC * _t(phi) / _TC) / (A * math.cos(phi) / math.sqrt(1 - (E * math.sin(phi)) ** 2))  # grid km per true km
    p = POOL_KM
    # The whole DWD composite (Germany and its borders), pooled to p km; positions are grid km from FRA.
    h, w = rows // p, cols // p
    pool = lambda a: a[:h * p, :w * p].reshape(h, p, w, p).max(axis=(1, 3))
    origin = (col0, row0)
    now = pool(frames[0])
    # Regional motion from the nowcast itself: the shift that best maps t0 onto t+60 min.
    motion = None
    if 60 in frames and (now > RAIN_MM_H).sum() > 20:
        a, b = np.log1p(now), np.log1p(pool(frames[60]))
        corr = np.fft.irfft2(np.conj(np.fft.rfft2(a - a.mean())) * np.fft.rfft2(b - b.mean()), s=a.shape)
        dy, dx = np.unravel_index(int(np.argmax(corr)), corr.shape)
        dy, dx = (dy - h if dy > h // 2 else dy), (dx - w if dx > w // 2 else dx)
        east, north = dx * p / scale, -dy * p / scale  # true km per hour
        if math.hypot(east, north) <= 120:
            motion = {"to_deg": round(math.degrees(math.atan2(east, north)) % 360), "speed_kmh": round(math.hypot(east, north)),
                      "east_kmh": round(float(east), 1), "north_kmh": round(float(north), 1), "basis": "regional shift between radar analysis and +60 min nowcast"}
    cells = []
    for cell, hull in _components(now, origin, fx, fy, scale):
        if motion:
            step = (motion["east_kmh"] * scale, motion["north_kmh"] * scale)  # grid km per hour
            cell["arrival"] = _arrival(hull, step)
            cell["outline_plus_60min"] = [from_grid(fx + (e + step[0]) * 1000, fy + (n + step[1]) * 1000) for e, n in hull]
        cells.append(cell)
    cells.sort(key=lambda c: c["distance_km"])
    # Every 15 min from the past hour (measured) to +120 min (nowcast), for the map's time slider.
    timeline = []
    for minutes in sorted(m for m in frames if m % 15 == 0):
        found = sorted((cell for cell, _ in _components(pool(frames[minutes]), origin, fx, fy, scale)), key=lambda c: -c["area_km2"])
        timeline.append({"minutes": minutes, "valid_time": iso(issued + timedelta(minutes=minutes)),
                         "kind": "measured" if minutes <= 0 else "nowcast", "cell_count": len(found),
                         "cells": [{"outline": [(round(la, 3), round(lo, 3)) for la, lo in c["outline"]], "max_mm_h": c["max_mm_h"],
                                    "area_km2": c["area_km2"], "distance_km": c["distance_km"]} for c in found[:TIMELINE_CELLS]]})
    nowcast = []
    for minutes in sorted(m for m in frames if m >= 0):
        near = frames[minutes][row0 - 5:row0 + 6, col0 - 5:col0 + 6]
        nowcast.append({"valid_time": iso(issued + timedelta(minutes=minutes)), "lead_minutes": minutes,
                        "max_mm_h_within_5km": round(float(near.max()), 2), "mean_mm_h_within_5km": round(float(near.mean()), 3)})
    return {"cells": cells[:150], "cell_count": len(cells), "motion": motion, "airport_nowcast": nowcast, "timeline": timeline}


def _components(grid, origin, fx, fy, scale):
    """Connected precipitation areas (8-neighbour) on the pooled grid, with their hull in grid km from FRA."""
    import numpy as np
    mask = grid >= RAIN_MM_H
    seen = np.zeros_like(mask)
    for i, j in zip(*np.nonzero(mask)):
        if seen[i, j]:
            continue
        stack, members = [(i, j)], []
        seen[i, j] = True
        while stack:
            y, x = stack.pop()
            members.append((y, x))
            for ny in (y - 1, y, y + 1):
                for nx in (x - 1, x, x + 1):
                    if 0 <= ny < grid.shape[0] and 0 <= nx < grid.shape[1] and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        if len(members) * POOL_KM ** 2 < 32:
            continue
        values = np.array([grid[y, x] for y, x in members])
        p, half = POOL_KM, POOL_KM / 2
        km = [(x * p + half - origin[0], origin[1] - (y * p + half)) for y, x in members]  # grid km east/north of FRA
        hull = _hull([(round(e + s1), round(n + s2)) for e, n in km for s1, s2 in ((half, half), (-half, -half), (half, -half), (-half, half))])
        ce = sum(e for e, _ in km) / len(km)
        cn = sum(n for _, n in km) / len(km)
        cell = {"area_km2": round(len(members) * POOL_KM ** 2 / scale ** 2), "max_mm_h": round(float(values.max()), 2), "mean_mm_h": round(float(values.mean()), 2),
                "distance_km": round(math.hypot(ce, cn) / scale), "bearing_deg": round(math.degrees(math.atan2(ce, cn)) % 360),
                "centroid": from_grid(fx + ce * 1000, fy + cn * 1000),
                "outline": [from_grid(fx + e * 1000, fy + n * 1000) for e, n in hull], "over_airport": _inside((0, 0), hull)}
        cell["direction_from_airport"] = _compass(cell["bearing_deg"])
        yield cell, hull


def _arrival(hull, step):
    """First time the moving outline covers the airport (5 km buffer). >120 min is extrapolation."""
    for minutes in range(0, 18 * 60 + 1, 15):
        k = minutes / 60
        moved = [(e + step[0] * k, n + step[1] * k) for e, n in hull]
        if any(_inside((de, dn), moved) for de in (-5, 0, 5) for dn in (-5, 0, 5)):
            return {"minutes": minutes, "basis": "radar_nowcast" if minutes <= 120 else "linear_extrapolation_beyond_nowcast"}
    return None


def read_rate(body):
    """One RADOLAN RY composite (ODIM HDF5, quantity RATE in mm/h) on the same 1 km grid as RV."""
    import h5py
    import numpy as np
    with h5py.File(io.BytesIO(body), "r") as h5:
        what = h5["dataset1/data1/what"].attrs
        if what["quantity"].decode() != "RATE" or h5["where"].attrs["xsize"] != 1100:
            raise ValueError("Unexpected RY radar product")
        raw = h5["dataset1/data1/data"][()].astype("float64")
        rate = raw * what["gain"] + what["offset"]
        rate[(raw == what["nodata"]) | (raw == what["undetect"])] = 0
        return np.clip(rate, 0, None)


def past_frames(client, issued, minutes=(60, 45, 30, 15)):
    """Measured precipitation for the past hour (RY, about 85 kB each); missing files are skipped."""
    frames = {}
    for back in minutes:
        at = issued - timedelta(minutes=back)
        url = RY_DIR + f"raa01-ry_10000-{at:%y%m%d%H%M}-dwd---bin.hdf5"
        try:
            body, _ = client.get("dwd_radar_ry", url, immutable=True, store=False)
            frames[-back] = read_rate(body)
        except (OSError, ValueError, KeyError):
            continue
    return frames


def latest_radar(client):
    listing, _ = client.get("dwd_radar_rv_listing", RADAR_DIR, store=False)
    names = sorted(set(re.findall(r'href="(composite_rv_\d{8}_\d{4}\.tar)"', listing.decode("utf-8", "replace"))))
    if not names:
        raise ValueError("No RV radar composite listed")
    body, meta = client.get("dwd_radar_rv", RADAR_DIR + names[-1], store=False)
    frames, issued = read_radar(body)
    frames.update(past_frames(client, issued))
    return {"status": "ok", "product": "DWD RADVOR RV composite (nowcast to +120 min) and RADOLAN RY (measured, past hour)",
            "url": meta["url"], "sha256": meta["sha256"], "fetched_at": meta["fetched_at"], "data_time": iso(issued),
            "type_basis": "radar has no precipitation type; cells inherit the airport forecast wet-bulb type",
            **radar_cells(frames, issued)}


# --- Refresh ---------------------------------------------------------------------------------

def build(now, snow_rows, radar, mos=None, observed=None, others=None):
    """others: GFS and ECMWF hourly forecasts for snow-mos-v3 ({"gfs"|"ecmwf": {valid_time: {t, p, snow}}}), optional."""
    first = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    by_time = {row["valid_time"]: row for row in snow_rows}
    # DWD MOSMIX for the same hour: an independent, post-processed benchmark with probabilities.
    mos_by_time = {r["valid_time"]: {k: v for k, v in r.items() if k != "valid_time"} for r in (mos or {}).get("rows", [])}
    nowcast = {}
    for point in (radar or {}).get("airport_nowcast", []):
        hour = iso(parse_time(point["valid_time"]).replace(minute=0) + timedelta(hours=1))
        nowcast[hour] = max(nowcast.get(hour, 0), point["max_mm_h_within_5km"])
    hours = []
    for i in range(48):
        stamp = iso(first + timedelta(hours=i))
        row = dict(by_time.get(stamp, {"valid_time": stamp}))
        level, reasons = service_level(row)
        rate = nowcast.get(stamp)
        kind = precip_type(row)
        if rate is not None and rate >= RAIN_MM_H and level in ("none", "unknown") and row.get("wet_bulb_c") is not None and row["wet_bulb_c"] <= 1.5:
            level, reasons = "leicht", reasons + ["radar_nowcast_precipitation"]
            kind = "snow" if row["wet_bulb_c"] <= 0.5 else "mixed"
        hours.append({"valid_time": stamp, "lead_time_hours": round((parse_time(stamp) - now).total_seconds() / 3600, 3),
                      "level": level, "probability": None, "reason_codes": reasons, "precip_type": kind,
                      "radar_nowcast_mm_h": rate, **{k: row.get(k) for k in (
                          "temperature_c", "dew_point_c", "wet_bulb_c", "precipitation_mm", "snowfall_cm",
                          "snow_depth_m", "freezing_level_m", "weather_code", "cloud_cover_pct", "model", "t850_c", "t925_c", "surface_temp_c")},
                      "warm_layer": warm_layer(row) if row.get("t850_c") is not None or row.get("t925_c") is not None else None,
                      "mosmix": mos_by_time.get(stamp)})
    from . import snow_ml, snow_mos, snow_mos_v3
    artifact = snow_ml.load_artifact()
    # The 6-hour model: snow-mos-v3 (ICON + GFS + ECMWF) when its coefficients exist, else snow-mos-v2 (ICON only).
    mos_artifact = snow_mos_v3.load_artifact() or snow_mos.load_artifact()
    if mos_artifact and artifact and mos_artifact["model_version"] == snow_mos_v3.MODEL_VERSION:
        windows = snow_mos_v3.predict_windows(hours, now, mos_artifact, artifact, others)
    elif mos_artifact and artifact:
        windows = snow_mos.predict_windows(hours, now, mos_artifact, artifact)
    else:
        windows = [None] * len(hours)
    for h, pp, w in zip(hours, snow_ml.predict_hours(hours, now, artifact), windows):
        # Hourly value from snow-pp-v1; the forecast-trained 6-hour model adds the chance for the next 6 hours.
        h["ml"] = None if pp is None else {**pp, "model": snow_ml.MODEL_VERSION, "p_winter_6h": w,
                                           "model_6h": mos_artifact["model_version"] if w is not None else None}
    # Today's correction: the first window again, with the METAR of the hour before it (snow-mos-v3-obs).
    from . import snow_obs
    correction = None
    if mos_artifact and mos_artifact["model_version"] == snow_mos_v3.MODEL_VERSION and hours:
        obs_artifact = snow_obs.load_artifact()
        metars = (observed or {}).get("metar_last_24h") or []
        obs = snow_obs.observation(metars, hours[0]["valid_time"])
        corrected = snow_obs.correct_first(hours, now, obs_artifact, artifact, others, obs)
        if corrected is not None and hours[0].get("ml"):
            hours[0]["ml"]["p_winter_6h_corrected"] = corrected
        correction = {"model_version": snow_obs.MODEL_VERSION, "applies_to": "first window (hours[0]) only",
                      "status": "applied" if corrected is not None else
                      "no_model_artifact" if obs_artifact is None else "no_observation" if obs is None else "no_inputs",
                      "observation": obs, "best_threshold": (obs_artifact or {}).get("best_threshold")}
    window_inputs = None
    if mos_artifact and mos_artifact["model_version"] == snow_mos_v3.MODEL_VERSION:
        window_inputs = {tag: bool((others or {}).get(tag)) for tag in snow_mos_v3.LIVE_MODELS}
        window_inputs["ecmwf_max_lead_hours"] = snow_mos_v3.ECMWF_MAX_LEAD_H
    ml_meta = ({"model_version": artifact["model_version"], "status": artifact["status"], "target": artifact["target"],
                "target_kind": artifact["target_kind"], "formula": artifact["formula"], "created_at": artifact["created_at"],
                "window_model": ({"model_version": mos_artifact["model_version"], "target": mos_artifact["target"],
                                  "best_threshold": mos_artifact.get("best_threshold"), "created_at": mos_artifact["created_at"],
                                  "other_models_available": window_inputs, "correction": correction}
                                 if mos_artifact else None)}
               if artifact else {"status": "unavailable"})
    first_type = next((h["precip_type"] for h in hours if h["precip_type"]), None) or (precip_type(hours[0]) if hours else None)
    if radar and radar.get("cells") is not None:
        wet = hours[0].get("wet_bulb_c") if hours else None
        kind = ("snow" if wet <= 0.5 else "mixed" if wet <= 1.5 else "rain") if wet is not None else "unknown"
        for cell in radar["cells"] + [c for frame in radar.get("timeline", []) for c in frame["cells"]]:
            cell["precip_type"] = kind
    return {"schema_version": "winter-0.1", "airport_icao": "EDDF", "generated_at": iso(now),
            "status": "provisional_rule_baseline", "method": "hand_written_rules_on_icon_forecast_plus_radar_nowcast",
            "ruleset": RULESET, "probability_status": "unavailable_no_ensemble_and_no_fraport_labels",
            "levels": list(LEVELS[1:]), "level_definitions": "placeholder thresholds; Fraport definitions not yet provided",
            "order_lead_hours": ORDER_LEAD_HOURS, "order_level": ORDER_LEVEL,
            "order": order_decision(hours, now), "hours": hours, "next_precip_type": first_type,
            "radar": radar or {"status": "unavailable"},
            "mosmix": {k: v for k, v in (mos or {}).items() if k != "rows"} or {"status": "unavailable"},
            "observed": observed or {}, "ml": ml_meta,
            "limitations": ["Service levels follow placeholder rules, not Fraport definitions or a trained model.",
                            "hours[].probability (service level) stays null: there are no Fraport winter-service records to train on.",
                            "hours[].ml is the probability of winter precipitation (a weather event at DWD 01420), not of a service order.",
                            "Radar cells use one regional motion vector; arrivals after 120 min are linear extrapolation.",
                            "Precipitation type of radar cells is the airport's forecast wet-bulb type, not measured.",
                            "Surface temperature is ICON's 0 cm soil temperature on a 2–7 km grid, not a runway sensor.",
                            "MOSMIX probabilities are DWD's, shown as a benchmark; they are not our model's output."]}


def refresh_winter(root, client, now=None, progress=print):
    from . import winter_sources as extra
    now = now or datetime.now(UTC)
    root = Path(root)
    errors = []

    def attempt(name, fetch, fallback):
        try:
            return fetch()
        except (OSError, ValueError, KeyError, IndexError, StopIteration, ImportError) as exc:
            errors.append({"source": name, "error": str(exc)[:300]})
            return fallback

    snow = attempt("snow forecast", lambda: snow_forecast(client), [])
    radar = attempt("DWD radar", lambda: latest_radar(client), None) or {"status": "unavailable", "error": errors[-1]["error"]}
    mos = attempt("DWD MOSMIX", lambda: extra.mosmix(client), None)
    metar = attempt("EDDF METAR history", lambda: extra.metar_history(client)[0], [])
    station = attempt("DWD station 01420", lambda: extra.station_now(client), None)
    from . import snow_mos_v3
    others = attempt("GFS/ECMWF forecast", lambda: snow_mos_v3.other_models(client, LAT, LON), None)
    for error in errors:
        progress(f"  winter: {error['source']} unavailable: {error['error']}", flush=True)
    archive = _merge_metars(root, metar)
    observed = {"metar": archive[-1] if archive else None, "metar_last_24h": [m for m in archive if parse_time(m["time"]) >= now - timedelta(hours=24)],
                "station": station}
    result = build(now, snow, radar, mos, observed, others)
    result["source_errors"] = errors
    # Protocol and check against observations (snow_log): log this refresh, then verify finished windows.
    from . import snow_log
    try:
        snow_log.remember(root, result)
        report = snow_log.build(root, now, archive, client)
        result["snow_verification"] = {k: report[k] for k in ("today_utc", "scores", "log", "order_lead_hours")}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append({"source": "snow verification", "error": str(exc)[:300]})
    write_json(root / "winter.json", result, compact=True)  # radar outlines make the indented file large
    # The regional field costs 36 forecast locations: refresh it at most hourly.
    field_path = root / "winter-field.json"
    if not field_path.exists() or (now.timestamp() - field_path.stat().st_mtime) > 3300:
        field = attempt("regional ICON field", lambda: extra.regional_field(client, now), None)
        if field:
            write_json(field_path, field, compact=True)
    if snow or mos:
        # Every input as it was known at issue time, for evaluation and later training; no labels.
        features = {"issued_at": iso(now), "source": "live_refresh", "radar_data_time": radar.get("data_time"), "radar_motion": radar.get("motion"),
                    "nearest_cell": {k: v for k, v in ((radar.get("cells") or [{}])[0]).items() if not k.startswith("outline")} or None,
                    "mosmix_issued_at": (mos or {}).get("issued_at"), "station": (station or {}).get("latest"),
                    "metar": observed["metar"], "hours": result["hours"]}
        path = root / "winter" / "features.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(json.dumps(features) + "\n")
    try:
        from .winter_eval import evaluate
        evaluate(root)
    except (OSError, ValueError, KeyError) as exc:
        progress(f"  winter: evaluation skipped: {exc}", flush=True)
    return result


def _merge_metars(root, rows):
    """Append-only archive of EDDF METARs (AWC keeps only recent days); these are the observation labels."""
    path = root / "winter" / "metar.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    known = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                known[row["time"]] = row
    new = [r for r in rows if r["time"] not in known]
    if new:
        with path.open("a") as f:
            for row in new:
                f.write(json.dumps(row) + "\n")
                known[row["time"]] = row
    return [known[t] for t in sorted(known)]
