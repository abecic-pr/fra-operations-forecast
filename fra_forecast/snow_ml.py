"""Winter-precipitation probability model for FRA (provisional extension, user-requested).

Target: winter precipitation at DWD station 01420 within the hour ending at the valid time:
snow, sleet (rain and snow), graupel, ice pellets, snow grains, freezing drizzle or freezing rain.
It is a weather event, NOT a Fraport winter-service order: those records are not available.

Two parts, fitted only on public data:
1. Type model (perfect prognosis). P(winter type | precipitation, T, Td, amount), a logistic
   regression on DWD hourly observations, winters 2000/01-2015/16 (fit) and 2016/17-2020/21
   (selection), Platt-recalibrated on 2021/22-2022/23 (the station's switch to automatic
   present-weather reports). Tested on the unseen winters 2023/24-2025/26.
2. Occurrence calibration. P(precipitation at 01420 | ICON-EU forecast), fitted on archived
   ICON-EU runs (Open-Meteo Single Runs) issued 3 Apr-14 Oct 2026.
P(winter precipitation) = P(precipitation) x E[P(type | T+e, Td+e)], with e ~ N(0, sigma(lead)).
sigma(lead) is the ICON 2 m temperature RMSE in the same fitting period.
Forecast-time test: ICON-EU runs available from 15 Oct 2026, leads 1/6/8/24 h.

The fitted coefficients are small and stored as JSON in fra_forecast/models/ so every
deployment can use them; inference needs no scikit-learn.
"""

import argparse
from datetime import datetime, timedelta
import io
import json
import math
from pathlib import Path
import zipfile

from .domain import UTC, iso, parse_time
from .sources import SourceClient, write_json

MODEL_VERSION = "snow-pp-v1"
MODEL_DIR = Path(__file__).resolve().parent / "models"
ARTIFACT = MODEL_DIR / f"{MODEL_VERSION}.json"
EVALUATION = MODEL_DIR / f"{MODEL_VERSION}-evaluation.json"

STATION = "01420"
LAT, LON = 50.0259, 8.5213
DWD = "https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/hourly/"
PRODUCTS = {  # product folder, file prefix, historical file name stem
    "ww": ("weather_phenomena", "WW", "19490101_20251231"),
    "td": ("dew_point", "TD", "19490101_20251231"),
    "rr": ("precipitation", "RR", "19950901_20251231"),
}
SINGLE_RUNS = "https://single-runs-api.open-meteo.com/v1/forecast"
RUN_FIELDS = "temperature_2m,dew_point_2m,precipitation,snowfall,temperature_850hPa,weather_code"
RUNS_FROM = datetime(2026, 4, 3, tzinfo=UTC)     # Single Runs archive for ICON-EU starts 2 Apr 2026
TEST_FROM = datetime(2026, 10, 15, tzinfo=UTC)   # first issue time of the forecast-time test
AVAILABLE_AFTER = timedelta(hours=3)             # assumption: a run is usable 3 h after its start
FORECAST_HOURS = 52
LEADS = (1, 6, 8, 24)                            # 8 h = the winter-service order lead time
COLD_MONTHS = (10, 11, 12, 1, 2, 3, 4)

# --- Labels ------------------------------------------------------------------------------------
# Manual SYNOP present weather (WMO 4677, ww 00-99). Codes 20-29 cover the past hour.
SYNOP_WINTER = {22, 23, 24, 26, 56, 57, 66, 67, 68, 69, *range(70, 80), 83, 84, 85, 86, 87, 88}
SYNOP_LIQUID = {20, 21, 25, *range(50, 56), 58, 59, *range(60, 66), 80, 81, 82, 91, 92}
SYNOP_UNKNOWN = {27, 89, 90, *range(93, 100)}
# Automatic stations report wawa (WMO 4680); DWD stores them as 100 + wawa.
WAWA_WINTER = {24, 25, 45, 46, 47, 48, 54, 55, 56, 64, 65, 66, 67, 68, *range(70, 79), 85, 86, 87}
WAWA_LIQUID = {23, 43, 44, 50, 51, 52, 53, 57, 58, 60, 61, 62, 63, 81, 82, 83, 84}
WAWA_UNKNOWN = {21, 22, 40, 41, 42, 80, 89, *range(90, 100)}


def ww_class(code):
    """'winter', 'liquid', 'none' or 'unknown' for a DWD WW value; None if not reported."""
    if code is None or code < 0:
        return None
    if code >= 100:
        wawa = code - 100
        return ("winter" if wawa in WAWA_WINTER else "liquid" if wawa in WAWA_LIQUID
                else "unknown" if wawa in WAWA_UNKNOWN else "none")
    return ("winter" if code in SYNOP_WINTER else "liquid" if code in SYNOP_LIQUID
            else "unknown" if code in SYNOP_UNKNOWN else "none")


def label(ww=None, wrtr=None, rs_ind=None, r1=None):
    """(precipitation, winter) for one hour; None where the reports do not say.

    WRTR (precipitation form of the gauge): 0 none, 1/6 rain, 4 unknown, 7 snow, 8 rain and snow.
    WRTR cannot show freezing rain, so an unreported freezing-rain hour reads as rain.
    """
    kind = ww_class(ww)
    gauge = None if rs_ind is None and r1 is None else bool(rs_ind == 1 or (r1 or 0) > 0)
    if kind == "winter" or wrtr in (7, 8):
        return True, True
    if kind == "liquid" or wrtr in (1, 6):
        return True, False
    if kind == "unknown" or wrtr == 4:
        return True, None
    if kind == "none" or wrtr == 0:
        return (True, None) if gauge else (False, False)
    return gauge, (False if gauge is False else None)


# --- Features ----------------------------------------------------------------------------------
TW_KNOTS = (-3, -2, -1, 0, 1, 2, 3, 4)
T_KNOTS = (-1, 0, 1, 2, 3, 4, 5)
TYPE_FEATURES = (["t", "td", "tw", "spread", "log_r"] + [f"tw>{k}" for k in TW_KNOTS] + [f"t>{k}" for k in T_KNOTS])
OCC_FEATURES = ["log_p", "log_p_window", "wet", "lead"]
GH_NODES = (-2.8569700138728, -1.3556261799742, 0.0, 1.3556261799742, 2.8569700138728)
GH_WEIGHTS = (0.0112574113277207, 0.222075922005613, 0.533333333333333, 0.222075922005613, 0.0112574113277207)


def wet_bulb(t, td):
    from .winter import wet_bulb as stull
    return stull(t, td)


def type_features(t, td, r):
    tw = wet_bulb(t, td)
    return ([t, td, tw, t - td, math.log1p(max(0.0, r or 0.0))]
            + [max(0.0, tw - k) for k in TW_KNOTS] + [max(0.0, t - k) for k in T_KNOTS])


def occurrence_features(precip, window_max, lead):
    p = max(0.0, precip or 0.0)
    return [math.log1p(p), math.log1p(max(p, window_max or 0.0)), float(p >= 0.1), lead / 48]


def _logit(model, x):
    z = model["intercept"] + sum(c * (v - m) / s for c, v, m, s in zip(model["coef"], x, model["mean"], model["scale"]))
    return 1 / (1 + math.exp(-max(-35.0, min(35.0, z))))


def sigma_for(artifact, lead):
    for band in artifact["temperature_sigma"]:
        if lead <= band["lead_max"]:
            return band["sigma_c"]
    return artifact["temperature_sigma"][-1]["sigma_c"]


def _recalibrate(model, p):
    cal = model.get("recalibration")
    if not cal:
        return p
    p = min(1 - 1e-6, max(1e-6, p))
    z = cal["a"] * math.log(p / (1 - p)) + cal["b"]
    return 1 / (1 + math.exp(-max(-35.0, min(35.0, z))))


def _type_p(model, x):
    return _recalibrate(model, _logit(model, x))


def p_type(artifact, t, td, r, sigma=0.0):
    model = artifact["type_model"]
    if not sigma:
        return _type_p(model, type_features(t, td, r))
    return sum(w * _type_p(model, type_features(t + sigma * x, td + sigma * x, r)) for x, w in zip(GH_NODES, GH_WEIGHTS))


def predict(artifact, t, td, precip, window_max, lead):
    """P(winter precipitation in the hour) from forecast inputs; None if an input is missing."""
    if artifact is None or t is None or td is None or precip is None:
        return None
    occ = _logit(artifact["occurrence_model"], occurrence_features(precip, window_max, lead))
    typ = p_type(artifact, t, min(td, t), precip, sigma_for(artifact, lead))
    return {"p_winter_precip": round(occ * typ, 4), "p_precip": round(occ, 4), "p_winter_if_precip": round(typ, 4)}


def load_artifact(path=ARTIFACT):
    try:
        artifact = json.loads(Path(path).read_text())
        return artifact if artifact.get("model_version") == MODEL_VERSION else None
    except (OSError, ValueError):
        return None


def predict_hours(rows, now, artifact=None):
    """ML probabilities for winter.json hours (ICON inputs). rows need temperature_c, dew_point_c, precipitation_mm."""
    artifact = artifact if artifact is not None else load_artifact()
    out = []
    for i, row in enumerate(rows):
        lead = max(0.0, (parse_time(row["valid_time"]) - now).total_seconds() / 3600)
        window = [rows[j].get("precipitation_mm") or 0 for j in (i - 1, i, i + 1) if 0 <= j < len(rows)]
        out.append(predict(artifact, row.get("temperature_c"), row.get("dew_point_c"), row.get("precipitation_mm"), max(window), lead))
    return out


# --- Data --------------------------------------------------------------------------------------
def _product_rows(body):
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        name = next(n for n in archive.namelist() if n.startswith("produkt_"))
        lines = archive.read(name).decode("latin-1").splitlines()
    head = [h.strip() for h in lines[0].split(";")]
    for line in lines[1:]:
        parts = [p.strip() for p in line.split(";")]
        if len(parts) >= len(head) - 1:
            yield dict(zip(head, parts))


def _num(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if v <= -999 else v


_LISTINGS = {}


def _historical_name(client, folder, prefix, station):
    """Find the station's historical file name (its date range differs per station) in the DWD folder listing."""
    import re
    if (folder, prefix) not in _LISTINGS:
        body, _ = client.get("dwd_hourly_listing", f"{DWD}{folder}/historical/", store=False)
        _LISTINGS[(folder, prefix)] = body.decode("latin-1")
    found = re.findall(rf"stundenwerte_{prefix}_{station}_\d{{8}}_\d{{8}}_hist\.zip", _LISTINGS[(folder, prefix)])
    return found[0] if found else None


def station_hours(client, station=STATION, since="2000010100"):
    """Merged hourly DWD rows for one station keyed by UTC hour 'YYYYMMDDHH' (DWD hourly times are UTC from 2000)."""
    hours, sources = {}, []
    for key, (folder, prefix, stem) in PRODUCTS.items():
        hist = (f"stundenwerte_{prefix}_{STATION}_{stem}_hist.zip" if station == STATION
                else _historical_name(client, folder, prefix, station))
        for part, name in (("historical", hist), ("recent", f"stundenwerte_{prefix}_{station}_akt.zip")):
            if not name:
                continue
            url = f"{DWD}{folder}/{part}/{name}"
            try:
                body, meta = client.get(f"dwd_hourly_{key}", url, immutable=True)
            except Exception:
                if station == STATION:
                    raise
                continue  # another station without this product: its hours stay unlabelled
            sources.append({"url": url, "sha256": meta["sha256"], "fetched_at": meta["fetched_at"]})
            for row in _product_rows(body):
                stamp = row["MESS_DATUM"]
                if stamp < since:
                    continue
                h = hours.setdefault(stamp, {})
                if key == "ww":
                    code = _num(row.get("WW"))
                    h["ww"] = None if code is None or code < 0 else int(code)
                elif key == "td":
                    h["t"], h["td"] = _num(row.get("TT")), _num(row.get("TD"))
                else:
                    h["r1"], h["rs_ind"] = _num(row.get("R1")), _num(row.get("RS_IND"))
                    wrtr = _num(row.get("WRTR"))
                    h["wrtr"] = None if wrtr is None or wrtr == 9 else int(wrtr)
    return hours, sources


def _stamp(at):
    return at.strftime("%Y%m%d%H")


def _time(stamp):
    return datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=UTC)


def winter_of(stamp):
    """Season label: Oct 2021-Apr 2022 -> 2021."""
    year, month = int(stamp[:4]), int(stamp[4:6])
    return year if month >= 7 else year - 1


def labelled(h):
    return label(h.get("ww"), h.get("wrtr"), None if h.get("rs_ind") is None else int(h["rs_ind"]), h.get("r1"))


def _parse_run(run, data, meta):
    h = data["hourly"]
    if not h.get("temperature_2m"):
        return None
    return {"run": run, "sha256": meta["sha256"],
            "rows": [{"valid": parse_time(t + ":00Z" if len(t) == 16 else t), "t": h["temperature_2m"][i],
                      "td": h["dew_point_2m"][i], "p": h["precipitation"][i], "snow": h["snowfall"][i],
                      "t850": h["temperature_850hPa"][i], "code": h["weather_code"][i]}
                     for i, t in enumerate(h["time"])]}


def fetch_runs(client, until, workers=8):
    """Archived 00 and 12 UTC ICON-EU runs. Cached as immutable; a run that cannot be fetched is skipped, never filled."""
    from concurrent.futures import ThreadPoolExecutor
    starts, run = [], RUNS_FROM
    while run + AVAILABLE_AFTER + timedelta(hours=24) <= until:
        starts.append(run)
        run += timedelta(hours=12)

    def one(start):
        url = (f"{SINGLE_RUNS}?latitude={LAT}&longitude={LON}&models=icon_eu&run={start:%Y-%m-%dT%H:%M}"
               f"&hourly={RUN_FIELDS}&forecast_hours={FORECAST_HOURS}&timezone=UTC")
        for attempt in range(3):
            try:
                return _parse_run(start, *client.json("single_run_icon_eu", url, immutable=True))
            except Exception as exc:
                if attempt == 2:
                    print(f"skip run {start:%Y-%m-%d %H}: {exc}", flush=True)
        return None

    with ThreadPoolExecutor(workers) as pool:
        runs = [r for r in pool.map(one, starts) if r]
    print(f"ICON-EU runs: {len(runs)} of {len(starts)}", flush=True)
    return runs


# --- Fitting and scores -------------------------------------------------------------------------
def _fit_logistic(X, y, C):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    X = np.asarray(X, float)
    mean, scale = X.mean(0), X.std(0)
    scale[scale < 1e-9] = 1
    model = LogisticRegression(C=C, max_iter=2000).fit((X - mean) / scale, y)
    return {"mean": [round(v, 6) for v in mean], "scale": [round(v, 6) for v in scale],
            "coef": [round(v, 6) for v in model.coef_[0]], "intercept": round(float(model.intercept_[0]), 6), "C": C}


def scores(pairs):
    """pairs of (probability or 0/1, observed bool)."""
    n = len(pairs)
    if not n:
        return {"n": 0}
    events = sum(o for _, o in pairs)
    hits = sum(1 for f, o in pairs if f >= .5 and o)
    misses = events - hits
    false = sum(1 for f, o in pairs if f >= .5 and not o)
    brier = sum((f - o) ** 2 for f, o in pairs) / n
    logloss = -sum(math.log(max(1e-6, f if o else 1 - f)) for f, o in pairs) / n
    return {"n": n, "events": events, "hits": hits, "misses": misses, "false_alarms": false,
            "pod": round(hits / events, 3) if events else None,
            "far": round(false / (hits + false), 3) if hits + false else None,
            "csi": round(hits / (hits + misses + false), 3) if hits + misses + false else None,
            "brier": round(brier, 5), "log_loss": round(logloss, 4)}


def with_skill(result, reference_brier):
    if result.get("n") and reference_brier:
        result["bss"] = round(1 - result["brier"] / reference_brier, 3)
    return result


def reliability(pairs, bins=(0, .05, .1, .2, .3, .5, .7, .9, 1.0001)):
    out = []
    for lo, hi in zip(bins, bins[1:]):
        inside = [(f, o) for f, o in pairs if lo <= f < hi]
        if inside:
            out.append({"from": lo, "to": min(1, hi), "n": len(inside),
                        "mean_forecast": round(sum(f for f, _ in inside) / len(inside), 3),
                        "observed_rate": round(sum(o for _, o in inside) / len(inside), 3)})
    return out


def type_dataset(hours):
    rows = []
    for stamp, h in hours.items():
        if int(stamp[4:6]) not in COLD_MONTHS or h.get("t") is None or h.get("td") is None:
            continue
        precip, winter = labelled(h)
        if precip and winter is not None:
            rows.append({"stamp": stamp, "winter": winter_of(stamp), "x": type_features(h["t"], min(h["td"], h["t"]), h.get("r1") or 0),
                         "t": h["t"], "tw": wet_bulb(h["t"], min(h["td"], h["t"])), "y": int(winter)})
    return rows


def fit_type(hours):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    data = type_dataset(hours)
    fit = [r for r in data if r["winter"] <= 2015]
    select = [r for r in data if 2016 <= r["winter"] <= 2020]
    calib = [r for r in data if 2021 <= r["winter"] <= 2022]   # first winters with automatic present-weather reports
    test = [r for r in data if 2023 <= r["winter"] <= 2025]
    best = None
    for C in (0.01, 0.1, 1.0, 10.0):
        model = _fit_logistic([r["x"] for r in fit], [r["y"] for r in fit], C)
        b = scores([(_logit(model, r["x"]), r["y"]) for r in select])["brier"]
        if best is None or b < best[0]:
            best = (b, C)
    train = fit + select
    model = _fit_logistic([r["x"] for r in train], [r["y"] for r in train], best[1])
    model["features"] = TYPE_FEATURES
    raw_cal = [min(1 - 1e-6, max(1e-6, _logit(model, r["x"]))) for r in calib]
    from sklearn.linear_model import LogisticRegression
    platt = LogisticRegression(C=1e6, max_iter=1000).fit(np.array([[math.log(p / (1 - p))] for p in raw_cal]), [r["y"] for r in calib])
    model["recalibration"] = {"method": "Platt scaling on the logit", "a": round(float(platt.coef_[0][0]), 6),
                              "b": round(float(platt.intercept_[0]), 6), "period": "winters 2021/22-2022/23",
                              "reason": "DWD 01420 switched to automatic present-weather reports in 2022"}
    hgb = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=40, random_state=42)
    hgb.fit(np.array([r["x"][:5] for r in train]), [r["y"] for r in train])
    hgb_p = hgb.predict_proba(np.array([r["x"][:5] for r in test]))[:, 1] if test else []
    rate = sum(r["y"] for r in train) / len(train)

    def block(rows, probs):
        clim = scores([(rate, r["y"]) for r in rows])
        out = {"climatology": clim}
        cands = {"ml_logistic": probs["ml"], "ml_without_recalibration": probs["raw"], "hgb_comparison": probs["hgb"],
                 "rule_wet_bulb_le_1_5": [float(r["tw"] <= 1.5) for r in rows], "rule_t_le_1_0": [float(r["t"] <= 1.0) for r in rows]}
        for name, ps in cands.items():
            out[name] = with_skill(scores(list(zip(ps, [r["y"] for r in rows]))), clim["brier"])
        return out

    raw_p = [_logit(model, r["x"]) for r in test]
    ml_p = [_type_p(model, r["x"]) for r in test]
    critical = [i for i, r in enumerate(test) if -1 <= r["tw"] <= 3]
    pick = lambda ps: [ps[i] for i in critical]
    evaluation = {
        "split": {"fit": "winters 2000/01-2015/16", "selection": "2016/17-2020/21 (choose C, then refit on fit+selection)",
                  "recalibration": "2021/22-2022/23 (switch to automatic reports)",
                  "test": "2023/24-2025/26", "months": "October-April",
                  "counts": {"fit": len(fit), "selection": len(select), "recalibration": len(calib), "test": len(test),
                             "test_winter_type": sum(r["y"] for r in test)}},
        "chosen_C": best[1], "train_winter_rate": round(rate, 4),
        "test_all": block(test, {"ml": ml_p, "raw": raw_p, "hgb": [float(p) for p in hgb_p]}),
        "test_wet_bulb_minus1_to_3": block([test[i] for i in critical], {"ml": pick(ml_p), "raw": pick(raw_p), "hgb": [float(p) for p in pick(list(hgb_p))]}),
        "reliability_test": reliability(list(zip(ml_p, [r["y"] for r in test]))),
        "reliability_test_without_recalibration": reliability(list(zip(raw_p, [r["y"] for r in test]))),
        "curve": [{"wet_bulb_c": tw, "p_winter_if_precip": round(_type_p(model, type_features(tw + 0.8, tw - 0.8, 0.5)), 3)}
                  for tw in [x / 2 for x in range(-8, 11)]],
        "note": "Observed inputs (perfect prognosis): this measures the type decision, not forecast skill. Test winters were never used for fitting or calibration.",
    }
    return model, evaluation, rate


def _row_at(run, valid):
    for i, row in enumerate(run["rows"]):
        if row["valid"] == valid:
            window = [run["rows"][j]["p"] or 0 for j in (i - 1, i, i + 1) if 0 <= j < len(run["rows"]) and run["rows"][j]["p"] is not None]
            return row, (max(window) if window else None)
    return None, None


def fit_occurrence(runs, hours):
    """Precipitation occurrence calibration and temperature error bands from runs issued before TEST_FROM."""
    X, y, errors = [], [], {}
    for run in runs:
        issued = run["run"] + AVAILABLE_AFTER
        if issued >= TEST_FROM:
            continue
        for lead in range(1, FORECAST_HOURS - 3):
            valid = issued + timedelta(hours=lead)
            if valid >= TEST_FROM:  # purge: no target inside the test period
                break
            row, window = _row_at(run, valid)
            obs = hours.get(_stamp(valid))
            if not row or not obs or row["p"] is None:
                continue
            precip, _ = labelled(obs)
            if precip is not None:
                X.append(occurrence_features(row["p"], window, lead)); y.append(int(precip))
            if obs.get("t") is not None and row["t"] is not None:
                errors.setdefault(lead, []).append(row["t"] - obs["t"])
    model = _fit_logistic(X, y, 1.0)
    model["features"] = OCC_FEATURES
    bands = []
    for lo, hi in ((1, 6), (7, 12), (13, 24), (25, 48)):
        e = [x for lead in range(lo, hi + 1) for x in errors.get(lead, [])]
        if e:
            bands.append({"lead_max": hi, "sigma_c": round(math.sqrt(sum(x * x for x in e) / len(e)), 2),
                          "bias_c": round(sum(e) / len(e), 2), "n": len(e)})
    return model, bands, {"pairs": len(X), "precip_rate": round(sum(y) / len(y), 4) if y else None}


def monthly_climatology(hours):
    counts = {}
    for stamp, h in hours.items():
        if winter_of(stamp) > 2020:
            continue
        _, winter = labelled(h)
        if winter is None:
            continue
        c = counts.setdefault(int(stamp[4:6]), [0, 0])
        c[0] += int(winter); c[1] += 1
    return {m: round(a / b, 5) for m, (a, b) in counts.items() if b}


def forecast_test(runs, hours, artifact, clim):
    from .winter import precip_type
    out, sample = {}, {}
    for lead in LEADS:
        rows = []
        for run in runs:
            issued = run["run"] + AVAILABLE_AFTER
            if issued < TEST_FROM:
                continue
            valid = issued + timedelta(hours=lead)
            row, window = _row_at(run, valid)
            obs = hours.get(_stamp(valid))
            if not row or not obs or row["t"] is None or row["td"] is None or row["p"] is None:
                continue
            _, winter = labelled(obs)
            if winter is None:
                continue
            p = predict(artifact, row["t"], row["td"], row["p"], window, lead)["p_winter_precip"]
            rule_row = {"precipitation_mm": row["p"], "temperature_c": row["t"], "dew_point_c": row["td"],
                        "wet_bulb_c": wet_bulb(row["t"], min(row["td"], row["t"])), "snowfall_cm": row["snow"],
                        "weather_code": row["code"], "t850_c": row["t850"]}
            rows.append({"y": int(winter), "ml": p, "clim": clim.get(valid.month, 0.0),
                         "rule": float(precip_type(rule_row) in ("snow", "mixed", "freezing")),
                         "icon_snowfall": float((row["snow"] or 0) > 0), "valid": iso(valid)})
        if not rows:
            out[str(lead)] = {"n": 0}
            continue
        ys = [r["y"] for r in rows]
        ref = scores(list(zip([r["clim"] for r in rows], ys)))
        out[str(lead)] = {"climatology": ref, **{name: with_skill(scores(list(zip([r[name] for r in rows], ys))), ref["brier"])
                                                for name in ("ml", "rule", "icon_snowfall")}}
        sample[str(lead)] = [r["valid"] for r in rows if r["y"]]
    return out, sample


def build_model(data_dir, now=None):
    now = now or datetime.now(UTC)
    client = SourceClient(Path(data_dir) / "snow_ml")
    hours, sources = station_hours(client)
    last_obs = _time(max(k for k, h in hours.items() if labelled(h)[1] is not None))
    runs = fetch_runs(client, min(now, last_obs + timedelta(hours=1)))
    type_model, type_eval, rate = fit_type(hours)
    occ_model, sigma, occ_info = fit_occurrence(runs, hours)
    artifact = {
        "model_version": MODEL_VERSION, "created_at": iso(now), "status": "provisional",
        "target": "winter precipitation (snow, sleet, graupel, ice pellets, freezing drizzle/rain) at DWD 01420 in the hour ending at the valid time",
        "target_kind": "observed_weather_event_not_service_order",
        "formula": "P = P(precipitation | ICON-EU) x mean over e~N(0, sigma(lead)) of P(winter type | T+e, Td+e, amount)",
        "type_model": type_model, "occurrence_model": occ_model, "temperature_sigma": sigma,
        "inputs": "ICON forecast 2 m temperature, dew point and hourly precipitation (live: Open-Meteo icon_seamless)",
        "limits": ["No vertical profile in training: freezing rain is left to the rule baseline's warm-layer check.",
                   "Labels are DWD present-weather and precipitation-form reports, not Fraport records.",
                   "Occurrence calibration and temperature errors come from April-October 2026 (mostly summer).",
                   "Live inputs come from icon_seamless (ICON-D2 first); the calibration used ICON-EU runs."],
        "sources": sources + [{"url": SINGLE_RUNS, "runs": len(runs), "model": "icon_eu",
                               "first_run": iso(runs[0]["run"]) if runs else None, "last_run": iso(runs[-1]["run"]) if runs else None}],
    }
    clim = monthly_climatology(hours)
    fc, events = forecast_test(runs, hours, artifact, clim)
    n_events = max((v.get("climatology", {}).get("events", 0) for v in fc.values()), default=0)
    evaluation = {
        "model_version": MODEL_VERSION, "generated_at": iso(now),
        "type_model": type_eval,
        "occurrence_fit": {**occ_info, "period": f"issued {RUNS_FROM:%Y-%m-%d} to {TEST_FROM - timedelta(days=1):%Y-%m-%d}", "temperature_sigma": sigma},
        "forecast_time_test": {"period": f"issued from {TEST_FROM:%Y-%m-%d} to {last_obs:%Y-%m-%d}", "availability": "run start + 3 h (assumed)",
                               "inputs": "archived ICON-EU runs only (no later data)", "label": artifact["target"],
                               "climatology": "monthly event rate, winters 2000/01-2020/21", "leads": fc, "event_valid_times": events,
                               "warning": "Fewer than 20 event hours: scores are not reliable." if n_events < 20 else None},
    }
    MODEL_DIR.mkdir(exist_ok=True)
    write_json(ARTIFACT, artifact)
    write_json(EVALUATION, evaluation)
    return artifact, evaluation


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    _, evaluation = build_model(args.data_dir)
    t = evaluation["type_model"]
    print(json.dumps({"type_test": t["test_all"], "type_critical": t["test_wet_bulb_minus1_to_3"],
                      "occurrence": evaluation["occurrence_fit"], "forecast_time": evaluation["forecast_time_test"]["leads"]}, indent=1))


if __name__ == "__main__":
    main()
