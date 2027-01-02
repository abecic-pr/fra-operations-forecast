"""Snow forecast log and its check against what happened: protocol, verification, today's view.

Protocol (data/winter/snow-log.jsonl, append-only): the 6-hour probabilities of each refresh exactly as
published, at most one entry per issue hour (the first, as in winter_eval), never rewritten.

Verification: once a window is over, it gets a label.
- provisional: EDDF METAR, available within minutes (winter precipitation as in snow_obs.PRECIP_FLAGS);
- final: DWD 01420 hourly present weather, the training label, which DWD publishes about a day later.
A final label replaces the provisional one. Missing reports leave a window unlabelled, never "no snow".

A window is named by its first forecast hour (valid_time of the hour ending then), as in winter.json
hours[].ml.p_winter_6h; it covers the six hours ending at that time and the five after it.
Today's view uses the four UTC blocks of the day (00-06, 06-12, 12-18, 18-24 UTC), the blocks the model
was trained and scored on. Labels are observed weather, not Fraport winter-service records.
"""

from datetime import datetime, timedelta
import json
from pathlib import Path

from . import snow_ml, snow_mos
from .domain import UTC, iso, parse_time
from .snow_obs import metar_hours

LOG = Path("winter") / "snow-log.jsonl"
DWD_CACHE = Path("winter") / "dwd-ww-01420.json"
DWD_WW_URL = f"{snow_ml.DWD}weather_phenomena/recent/stundenwerte_WW_{snow_ml.STATION}_akt.zip"
DWD_REFETCH_S = 3 * 3600
ORDER_LEAD_H = 8
MIN_EVENTS = 10  # fewer verified snow windows than this: scores are shown with a warning


# --- Protocol -----------------------------------------------------------------------------------
def entry(result):
    """The compact log entry for one winter.json result."""
    windows = []
    for h in result.get("hours", []):
        ml = h.get("ml") or {}
        if ml.get("p_winter_6h") is None:
            continue
        w = {"first_hour": h["valid_time"], "lead_h": h.get("lead_time_hours"), "p": ml["p_winter_6h"]}
        if ml.get("p_winter_6h_corrected") is not None:
            w["p_corrected"] = ml["p_winter_6h_corrected"]
        windows.append(w)
    meta = (result.get("ml") or {}).get("window_model") or {}
    return {"issued_at": result["generated_at"], "model_6h": meta.get("model_version"), "thresholds": meta.get("best_threshold"),
            "correction": meta.get("correction"), "windows": windows}


def read_log(root):
    path = Path(root) / LOG
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def remember(root, result):
    """Append the result's windows unless this issue hour is already logged. Returns True if written."""
    item = entry(result)
    if not item["windows"]:
        return False
    hour = item["issued_at"][:13]
    log = read_log(root)
    if any(e["issued_at"][:13] == hour for e in log[-48:]):
        return False
    path = Path(root) / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(item) + "\n")
    return True


# --- Labels -------------------------------------------------------------------------------------
def window_hours(first_hour):
    first = parse_time(first_hour)
    return [first + timedelta(hours=k) for k in range(snow_mos.BLOCK)]


def metar_label(metar_by_hour, first_hour):
    """1/0/None from METAR hours, with the same rule as the training label (any winter hour; enough dry hours for 0)."""
    labels = [metar_by_hour.get(iso(t)) for t in window_hours(first_hour)]
    if any(labels):
        return 1
    return 0 if sum(1 for x in labels if x is False) >= snow_mos.MIN_LABELLED else None


def dwd_label(dwd_hours, first_hour):
    start = (parse_time(first_hour) - timedelta(hours=1)).strftime("%Y%m%d%H")
    return snow_mos.block_label(dwd_hours, start)


def parse_dwd_ww(body):
    """DWD hourly present weather zip -> {"YYYYMMDDHH": {"ww": code}} (hour ending, UTC)."""
    hours = {}
    for row in snow_ml._product_rows(body):
        code = snow_ml._num(row.get("WW"))
        hours[row["MESS_DATUM"]] = {"ww": None if code is None or code < 0 else int(code)}
    return hours


def dwd_hours(root, client, now):
    """Final labels from DWD, cached for three hours; {} if unavailable (the provisional label then stands)."""
    path = Path(root) / DWD_CACHE
    try:
        cached = json.loads(path.read_text())
        if (now - parse_time(cached["fetched_at"])).total_seconds() < DWD_REFETCH_S:
            return cached["hours"], cached
    except (OSError, ValueError, KeyError):
        cached = None
    if client is None:
        return (cached or {}).get("hours", {}), cached
    try:
        body, meta = client.get("dwd_hourly_ww_recent", DWD_WW_URL)
        hours = parse_dwd_ww(body)
    except (OSError, ValueError, KeyError) as exc:
        return (cached or {}).get("hours", {}), {**(cached or {}), "error": str(exc)[:200]}
    since = (now - timedelta(days=60)).strftime("%Y%m%d%H")
    data = {"url": DWD_WW_URL, "fetched_at": iso(now), "sha256": meta.get("sha256"),
            "last_hour": max(hours) if hours else None, "hours": {k: v for k, v in hours.items() if k >= since}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return data["hours"], data


def label(first_hour, metar_by_hour, dwd):
    final = dwd_label(dwd, first_hour)
    if final is not None:
        return final, "dwd_01420_final"
    provisional = metar_label(metar_by_hour, first_hour)
    return (provisional, "eddf_metar_provisional") if provisional is not None else (None, None)


# --- Verification -------------------------------------------------------------------------------
def issued_for(log, first_hour, before):
    """The latest logged forecast of this window issued at or before `before`: (entry, window) or (None, None)."""
    for e in reversed(log):
        if parse_time(e["issued_at"]) > before:
            continue
        for w in e["windows"]:
            if w["first_hour"] == first_hour:
                return e, w
    return None, None


def outcome(p, threshold, y):
    if p is None or threshold is None or y is None:
        return None
    alarm = p >= threshold
    return ("hit" if y else "false_alarm") if alarm else ("miss" if y else "correct_no")


def threshold_for(e, lead_h):
    day = "0" if lead_h < 12 else "1" if lead_h < 36 else "2"
    return (e.get("thresholds") or {}).get(day)


def block_view(log, first_hour, now, metar_by_hour, dwd):
    """One UTC block: the forecast at the order lead (8 h before it began) and the latest one, and what happened."""
    start = parse_time(first_hour) - timedelta(hours=1)
    end = start + timedelta(hours=snow_mos.BLOCK)
    y, source = label(first_hour, metar_by_hour, dwd) if now >= end else (None, None)
    view = {"start": iso(start), "end": iso(end), "first_hour": first_hour,
            "state": "over" if now >= end else "running" if now >= start else "ahead",
            "observed": None if y is None else bool(y), "label_source": source, "forecasts": {}}
    if view["state"] == "over" and y is None:
        view["state"] = "over_unlabelled"
    # "latest" is the last refresh before the window's first hour ended: the one that could use the observation
    # of the hour before the block, so up to one hour into the block (as the newest run in training).
    for name, before in (("order", start - timedelta(hours=ORDER_LEAD_H)), ("latest", min(now, parse_time(first_hour)))):
        e, w = issued_for(log, first_hour, before)
        if w is None:
            view["forecasts"][name] = None
            continue
        lead = (parse_time(first_hour) - parse_time(e["issued_at"])).total_seconds() / 3600
        corrected = name == "latest" and "p_corrected" in w
        th = ((e.get("correction") or {}).get("best_threshold") if corrected else None) or threshold_for(e, lead)
        p = w["p_corrected"] if corrected else w["p"]
        view["forecasts"][name] = {"issued_at": e["issued_at"], "lead_h": round(lead, 1), "p": p, "p_v3": w["p"],
                                   "threshold_v3": threshold_for(e, lead), "corrected": corrected, "threshold": th,
                                   "alarm": None if th is None else p >= th, "outcome": outcome(p, th, y)}
    return view


def today(log, now, metar_by_hour, dwd):
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return [block_view(log, iso(midnight + timedelta(hours=h + 1)), now, metar_by_hour, dwd) for h in (0, 6, 12, 18)]


def scores(pairs):
    """pairs: (p, y, threshold). Brier and counts at each forecast's own threshold."""
    n = len(pairs)
    if not n:
        return {"n": 0}
    counts = {"hit": 0, "miss": 0, "false_alarm": 0, "correct_no": 0}
    for p, y, th in pairs:
        o = outcome(p, th, y)
        if o:
            counts[o] += 1
    events = sum(y for _, y, _ in pairs)
    alarms = counts["hit"] + counts["false_alarm"]
    return {"n": n, "events": events, "brier": round(sum((p - y) ** 2 for p, y, _ in pairs) / n, 4), **counts,
            "pod": round(counts["hit"] / events, 3) if events else None,
            "far": round(counts["false_alarm"] / alarms, 3) if alarms else None}


def verify(log, now, metar_by_hour, dwd):
    """Scores over finished UTC blocks, for the forecast at the order lead and the latest before the block."""
    blocks = sorted({w["first_hour"] for e in log for w in e["windows"]
                     if parse_time(w["first_hour"]).hour in (1, 7, 13, 19)
                     and parse_time(w["first_hour"]) + timedelta(hours=snow_mos.BLOCK - 1) <= now})
    order, latest, latest_v3, sources = [], [], [], {"dwd_01420_final": 0, "eddf_metar_provisional": 0}
    for first in blocks:
        view = block_view(log, first, now, metar_by_hour, dwd)
        if view["observed"] is None:
            continue
        sources[view["label_source"]] += 1
        y = int(view["observed"])
        if view["forecasts"]["order"]:
            f = view["forecasts"]["order"]
            order.append((f["p"], y, f["threshold"]))
        if view["forecasts"]["latest"]:
            f = view["forecasts"]["latest"]
            latest.append((f["p"], y, f["threshold"]))
            latest_v3.append((f["p_v3"], y, f["threshold_v3"]))
    result = {"labelled_blocks": len(latest) if latest else len(order), "label_sources": sources,
              "order_lead": scores(order), "latest": scores(latest), "latest_without_correction": scores(latest_v3)}
    events = max(result["order_lead"].get("events", 0), result["latest"].get("events", 0))
    result["warning"] = (f"Only {events} verified snow windows: too few for reliable scores." if events < MIN_EVENTS else None)
    return result


def build(root, now, metars, client=None):
    """Today's view and running scores from the log; writes data/winter-snow-verification.json."""
    root = Path(root)
    log = read_log(root)
    metar_by_hour = metar_hours(metars)
    dwd, dwd_meta = dwd_hours(root, client, now)
    report = {"schema_version": "winter-snow-verification-0.1", "generated_at": iso(now),
              "log": {"entries": len(log), "first_issue": log[0]["issued_at"] if log else None,
                      "path": str(LOG), "rule": "first refresh of each issue hour, append-only"},
              "labels": {"provisional": "EDDF METAR: snow, sleet, graupel, ice pellets, freezing drizzle or rain in an hour",
                         "final": "DWD 01420 hourly present weather (the training label), about a day later",
                         "dwd_last_hour": (dwd_meta or {}).get("last_hour"), "dwd_error": (dwd_meta or {}).get("error"),
                         "kind": "observed_weather_event_not_service_order"},
              "order_lead_hours": ORDER_LEAD_H, "today_utc": today(log, now, metar_by_hour, dwd),
              "scores": verify(log, now, metar_by_hour, dwd),
              "limitations": ["On Vercel the log lives in per-instance storage and starts empty after a cold start; "
                              "a persistent server or local run keeps it.",
                              "Labels are observed weather at EDDF/01420, not Fraport winter-service orders.",
                              "The corrected probability uses the METAR of the hour before the window; the model was trained "
                              "with DWD 01420 present weather."]}
    (root / "winter-snow-verification.json").write_text(json.dumps(report, indent=1))
    return report
