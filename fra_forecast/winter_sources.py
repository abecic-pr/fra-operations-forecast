"""Additional winter-service sources: DWD MOSMIX, EDDF METAR history, DWD station 01420 (10 min)
and a regional ICON grid for the snow line.

Each parser keeps units explicit and returns None for missing values; nothing is filled in.
METAR present weather is observed weather, a proxy for winter-service need, not an order record.
"""
from datetime import datetime, timedelta
import io
import json
import re
from urllib.parse import urlencode
import zipfile

from .domain import UTC, iso, number, parse_time

MOSMIX_URL = "https://opendata.dwd.de/weather/local_forecasts/mos/MOSMIX_L/single_stations/10637/kml/MOSMIX_L_LATEST_10637.kmz"
METAR_URL = "https://aviationweather.gov/api/data/metar?ids=EDDF&format=json&hours={hours}"
DWD_10MIN = "https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/10_minutes/{kind}/now/10minutenwerte_{name}_01420_now.zip"
STATION_01420 = (50.0259, 8.5213)
# Regional grid over Germany for the snow-line layer: 6 × 6 points in one request (Open-Meteo counts
# each location against the daily limit, so the field is refreshed at most hourly).
GRID_LATS = [round(47.6 + 1.4 * i, 1) for i in range(6)]
GRID_LONS = [round(6.4 + 1.6 * i, 1) for i in range(6)]
FIELD_VARS = "temperature_2m,dew_point_2m,precipitation,snowfall"

# --- DWD MOSMIX_L, station 10637 Frankfurt/M ----------------------------------------------------
# Parameters (DWD MOSMIX parameter table): TTT, Td, T5cm in K; RR1c, RRS1c in kg/m² (= mm) in the
# last hour; wwP, wwS, wwZ, wwF are probabilities in % for precipitation, solid precipitation,
# freezing precipitation and fog in the last hour.
MOSMIX_FIELDS = {"TTT": "t2m_c", "Td": "dew_c", "T5cm": "t5cm_c", "RR1c": "precip_mm", "RRS1c": "snow_equiv_mm",
                 "wwP": "p_precip", "wwS": "p_solid", "wwZ": "p_freezing", "wwF": "p_fog"}


def parse_mosmix(kmz):
    with zipfile.ZipFile(io.BytesIO(kmz)) as archive:
        text = archive.read(archive.namelist()[0]).decode("utf-8", "replace")
    issued = re.search(r"<dwd:IssueTime>([^<]+)</dwd:IssueTime>", text)
    steps = re.findall(r"<dwd:TimeStep>([^<]+)</dwd:TimeStep>", text)
    if not issued or not steps:
        raise ValueError("MOSMIX file has no issue time or time steps")
    values = {}
    for name, key in MOSMIX_FIELDS.items():
        found = re.search(rf'<dwd:Forecast dwd:elementName="{name}">\s*<dwd:value>([^<]*)</dwd:value>', text)
        raw = found.group(1).split() if found else []
        if raw and len(raw) != len(steps):
            raise ValueError(f"MOSMIX {name}: {len(raw)} values for {len(steps)} steps")
        values[key] = [None if v == "-" else float(v) for v in raw] or [None] * len(steps)
    rows = []
    for i, step in enumerate(steps):
        row = {"valid_time": iso(parse_time(step.replace(".000Z", "Z")))}
        for key, series in values.items():
            v = series[i]
            if v is not None and key in ("t2m_c", "dew_c", "t5cm_c"):
                v = round(v - 273.15, 2)  # K → °C
            row[key] = v
        rows.append(row)
    return {"issued_at": iso(parse_time(issued.group(1).replace(".000Z", "Z"))), "station": "10637", "rows": rows}


def mosmix(client):
    body, meta = client.get("mosmix", MOSMIX_URL)
    result = parse_mosmix(body)
    result.update(url=MOSMIX_URL, fetched_at=meta["fetched_at"], sha256=meta["sha256"])
    return result


# --- EDDF METAR history (AWC keeps about the last 8–15 days) -------------------------------------
WX = {"snow": r"(?<![A-Z])(SN|SG|SHSN|BLSN|DRSN)", "freezing": r"FZ(RA|DZ|UP)", "ice_pellets": r"PL",
      "graupel": r"(GS|GR)", "rain": r"(?<!FZ)(RA|SHRA)", "drizzle": r"(?<!FZ)DZ", "freezing_fog": r"FZFG",
      "fog": r"(?<!FZ)FG", "mist": r"BR"}


def metar_flags(wx):
    wx = wx or ""
    # Codes after VC (in the vicinity) are not at the airport.
    here = " ".join(part for part in wx.split() if not part.startswith("VC"))
    flags = {name: bool(re.search(pattern, here)) for name, pattern in WX.items()}
    flags["winter_weather"] = any(flags[k] for k in ("snow", "freezing", "ice_pellets", "graupel", "freezing_fog"))
    return flags


def parse_metars(items):
    rows = {}
    for item in items or []:
        stamp = item.get("reportTime") or (iso(datetime.fromtimestamp(item["obsTime"], UTC)) if item.get("obsTime") else None)
        if not stamp:
            continue
        time = iso(parse_time(stamp.replace(".000Z", "Z")))
        rows[time] = {"time": time, "type": item.get("metarType"), "temp_c": number(item.get("temp")), "dew_c": number(item.get("dewp")),
                      "wx": item.get("wxString"), "raw": item.get("rawOb"), **metar_flags(item.get("wxString"))}
    return [rows[t] for t in sorted(rows)]


WX_TOKEN = re.compile(r"^(\+|-|VC)?(MI|PR|BC|DR|BL|SH|TS|FZ)?((DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PO|SQ|FC|SS|DS)+)$")


def wx_from_raw(raw):
    """Present-weather groups of a raw METAR, up to the trend part (TEMPO/BECMG/NOSIG) and without RE (recent) groups."""
    tokens = []
    for token in (raw or "").split()[2:]:
        if token in ("TEMPO", "BECMG", "NOSIG", "RMK") or token.startswith("Q") and token[1:].isdigit():
            break
        if WX_TOKEN.match(token) and not token.startswith("RE"):
            tokens.append(token)
    return " ".join(tokens) or None


def iem_metars(client, start, end):
    """Longer EDDF METAR history from the Iowa Environmental Mesonet (raw reports → present weather)."""
    from .sources import iem_observations
    rows = []
    for r in iem_observations(client, start, end):
        wx = wx_from_raw(r["raw_metar"])
        rows.append({"time": r["valid_time"], "type": "METAR", "temp_c": None, "dew_c": None, "wx": wx, "raw": r["raw_metar"],
                     "source": "iem", **metar_flags(wx)})
    return rows


def metar_history(client, hours=360):
    data, meta = client.json("awc_metar_history", METAR_URL.format(hours=hours))
    return parse_metars(data), meta


# --- DWD station 01420, 10-minute air temperature and precipitation -------------------------------

def parse_dwd_10min(body, fields):
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        name = next(n for n in archive.namelist() if n.startswith("produkt"))
        lines = archive.read(name).decode("latin-1").splitlines()
    header = [h.strip() for h in lines[0].split(";")]
    rows = []
    for line in lines[1:]:
        cells = dict(zip(header, (c.strip() for c in line.split(";"))))
        if not cells.get("MESS_DATUM"):
            continue
        row = {"time": iso(datetime.strptime(cells["MESS_DATUM"], "%Y%m%d%H%M").replace(tzinfo=UTC)), "quality": cells.get("QN")}
        for source, key in fields.items():
            v = number(cells.get(source))
            row[key] = None if v is None or v <= -999 else v
        rows.append(row)
    return rows


def station_now(client):
    """Latest 10-minute values at DWD 01420; 'now' data are not quality-controlled (provisional)."""
    temp_body, temp_meta = client.get("dwd_10min_temperature", DWD_10MIN.format(kind="air_temperature", name="TU"))
    rain_body, _ = client.get("dwd_10min_precipitation", DWD_10MIN.format(kind="precipitation", name="nieder"))
    temp = parse_dwd_10min(temp_body, {"TT_10": "t2m_c", "TM5_10": "t5cm_c", "RF_10": "rh_pct", "TD_10": "dew_c"})
    rain = {r["time"]: r for r in parse_dwd_10min(rain_body, {"RWS_10": "precip_mm", "RWS_IND_10": "precip_indicator"})}
    rows = [{**r, **{k: rain.get(r["time"], {}).get(k) for k in ("precip_mm", "precip_indicator")}} for r in temp]
    latest = next((r for r in reversed(rows) if r["t2m_c"] is not None), None)
    return {"station": "01420", "latitude": STATION_01420[0], "longitude": STATION_01420[1], "latest": latest,
            "last_hour": rows[-6:], "status": "provisional_not_quality_controlled", "fetched_at": temp_meta["fetched_at"]}


# --- Regional ICON grid: precipitation type per point and hour ------------------------------------

def parse_field(data, fetched_at):
    from .winter import wet_bulb
    points = data if isinstance(data, list) else [data]
    times = points[0]["hourly"]["time"] if points else []
    out = {"times": [iso(parse_time(t + "Z")) for t in times], "points": []}
    for point in points:
        h, units = point["hourly"], point.get("hourly_units", {})
        if units.get("temperature_2m") != "°C" or units.get("snowfall") != "cm":
            raise ValueError("Unexpected units in the regional field")
        wb = [wet_bulb(t, d) if t is not None and d is not None else None for t, d in zip(h["temperature_2m"], h["dew_point_2m"])]
        out["points"].append({"lat": round(point["latitude"], 3), "lon": round(point["longitude"], 3),
                              "t2m_c": h["temperature_2m"], "wet_bulb_c": wb, "precip_mm": h["precipitation"], "snowfall_cm": h["snowfall"]})
    out["fetched_at"] = fetched_at
    return out


def regional_field(client, now):
    lats = [la for la in GRID_LATS for _ in GRID_LONS]
    lons = [lo for _ in GRID_LATS for lo in GRID_LONS]
    params = {"latitude": ",".join(map(str, lats)), "longitude": ",".join(map(str, lons)), "hourly": FIELD_VARS,
              "models": "icon_seamless", "forecast_hours": 49, "timezone": "UTC"}
    url = "https://api.open-meteo.com/v1/forecast?" + urlencode(params)
    data, meta = client.json("forecast_snow_field", url)
    field = parse_field(data, meta["fetched_at"])
    field.update(schema_version="winter-field-0.1", generated_at=iso(now), source={"name": "Open-Meteo ICON (icon_seamless)", "url": url.split("?")[0]},
                 note="Forecast precipitation type per grid point from wet-bulb temperature; a model field, not an observation.")
    return field
