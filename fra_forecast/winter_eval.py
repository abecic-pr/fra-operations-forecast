"""Evaluation of winter forecasts against observed EDDF weather (METAR), at 1 / 6 / 24 h lead.

Inputs are only forecasts as they were issued: live refreshes (winter/features.jsonl) and, optionally,
archived ICON-EU runs (winter/backfill.jsonl, built by `backfill`). Labels are METAR present-weather
codes: snow, freezing precipitation, ice pellets, graupel or freezing fog at the airport within the hour.
That is observed winter weather, a proxy; it is not a Fraport winter-service record.

Run: python -m fra_forecast.winter_eval [--backfill-days N] [--data-dir data]
"""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path

from .domain import UTC, iso, parse_time
from .sources import SourceClient, write_json

LEADS = (1, 6, 24)
LABEL = "METAR at EDDF reports snow, freezing precipitation, ice pellets, graupel or freezing fog within the hour ending at the valid time"


def _jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def labels(metars):
    """valid hour → True/False; hours without any METAR stay unlabelled."""
    by_hour = {}
    for m in metars:
        t = parse_time(m["time"])
        hour = t.replace(minute=0, second=0, microsecond=0) + (timedelta(hours=1) if t.minute else timedelta())
        by_hour[iso(hour)] = by_hour.get(iso(hour), False) or bool(m.get("winter_weather"))
    return by_hour


def predictions(runs):
    """(source, lead, valid) → prediction row, keeping the first issue per hour so frequent refreshes do not dominate."""
    seen, out = set(), []
    for run in runs:
        issued = parse_time(run["issued_at"])
        key_issue = (run.get("source", "live_refresh"), issued.replace(minute=0, second=0, microsecond=0))
        if key_issue in seen:
            continue
        seen.add(key_issue)
        for h in run["hours"]:
            lead = (parse_time(h["valid_time"]) - issued).total_seconds() / 3600
            bucket = next((L for L in LEADS if L - 0.5 <= lead < L + 0.5), None)
            if bucket is None:
                continue
            mos = h.get("mosmix") or {}
            p_mos = None
            if mos.get("p_solid") is not None or mos.get("p_freezing") is not None:
                p_mos = min(1.0, ((mos.get("p_solid") or 0) + (mos.get("p_freezing") or 0)) / 100)
            out.append({"source": run.get("source", "live_refresh"), "lead": bucket, "valid": h["valid_time"],
                        "rule": None if h.get("level") in (None, "unknown") else h["level"] != "none",
                        "icon_type": None if h.get("level") in (None, "unknown") else h.get("precip_type") in ("snow", "mixed", "freezing"),
                        "mosmix": p_mos, "ml": (h.get("ml") or {}).get("p_winter_precip")})
    return out


def scores(pairs):
    """pairs: (forecast, observed) with forecast bool or probability."""
    n = len(pairs)
    if not n:
        return {"n": 0}
    events = sum(1 for _, o in pairs if o)
    hits = sum(1 for f, o in pairs if f >= .5 and o)
    misses = sum(1 for f, o in pairs if f < .5 and o)
    false = sum(1 for f, o in pairs if f >= .5 and not o)
    brier = sum((float(f) - float(o)) ** 2 for f, o in pairs) / n
    return {"n": n, "events": events, "hits": hits, "misses": misses, "false_alarms": false,
            "pod": round(hits / events, 3) if events else None,
            "far": round(false / (hits + false), 3) if hits + false else None,
            "csi": round(hits / (hits + misses + false), 3) if hits + misses + false else None,
            "brier": round(brier, 4)}


def evaluate(root):
    root = Path(root)
    metars = _jsonl(root / "winter" / "metar.jsonl")
    observed = labels(metars)
    runs = _jsonl(root / "winter" / "features.jsonl") + _jsonl(root / "winter" / "backfill.jsonl")
    rows = [p for p in predictions(runs) if p["valid"] in observed]
    result = {"schema_version": "winter-evaluation-0.1", "generated_at": iso(datetime.now(UTC)), "label": LABEL,
              "label_kind": "observed_weather_proxy_not_service_record",
              "coverage": {"metar_reports": len(metars), "labelled_hours": len(observed), "event_hours": sum(observed.values()),
                           "first": min(observed) if observed else None, "last": max(observed) if observed else None,
                           "forecast_runs": len(runs), "matched_forecasts": len(rows)},
              "models": {"rule": "winter_rules provisional: level ≥ light", "icon_type": "ICON precipitation type snow/sleet/freezing",
                         "mosmix": "DWD MOSMIX P(solid) + P(freezing), last hour",
                         "ml": "snow-pp-v1 P(winter precipitation); trained without freezing fog, which this label includes", "climatology": "event rate of this sample (in-sample reference)"},
              "leads": {}}
    for lead in LEADS:
        at = [r for r in rows if r["lead"] == lead]
        base = (sum(observed[r["valid"]] for r in at) / len(at)) if at else None
        entry = {}
        for model in ("rule", "icon_type", "mosmix", "ml"):
            pairs = [(float(r[model]), observed[r["valid"]]) for r in at if r[model] is not None]
            entry[model] = scores(pairs)
            if base is not None and entry[model]["n"]:
                ref = sum((base - o) ** 2 for _, o in pairs) / len(pairs)
                entry[model]["bss_vs_climatology"] = round(1 - entry[model]["brier"] / ref, 3) if ref else None
        entry["climatology"] = {"n": len(at), "event_rate": round(base, 3) if base is not None else None}
        result["leads"][str(lead)] = entry
    events = result["coverage"]["event_hours"]
    result["warning"] = ("Too few observed winter-weather hours for reliable scores." if events < 20 else None)
    write_json(root / "winter-evaluation.json", result)
    return result


def backfill(root, client, days, now=None):
    """Archived ICON-EU runs (Open-Meteo Single Runs) as forecast inputs. Availability is assumed 3 h after the run start."""
    from urllib.parse import urlencode
    from .winter import SNOW_FIELDS, build, parse_snow_forecast
    now = now or datetime.now(UTC)
    root = Path(root)
    path = root / "winter" / "backfill.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {r["run"] for r in _jsonl(path)}
    start = (now - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    fields = SNOW_FIELDS.replace(",weather_code", "")
    added = 0
    run = start
    while run < now - timedelta(hours=6):
        key = iso(run)
        if key not in done:
            params = {"latitude": 50.0333, "longitude": 8.5706, "hourly": fields, "models": "icon_eu",
                      "run": run.strftime("%Y-%m-%dT%H:%M"), "forecast_hours": 30, "timezone": "UTC"}
            data, meta = client.json("single_run_snow", "https://single-runs-api.open-meteo.com/v1/forecast?" + urlencode(params), immutable=True)
            issued = run + timedelta(hours=3)
            rows = [r for r in parse_snow_forecast(data, meta) if parse_time(r["valid_time"]) > issued]
            result = build(issued, rows, None)
            with path.open("a") as f:
                f.write(json.dumps({"run": key, "issued_at": iso(issued), "source": "single_run_icon_eu",
                                    "availability_basis": "run start + 3 h (assumed)", "hours": result["hours"][:30]}) + "\n")
            added += 1
        run += timedelta(hours=6)
    return added


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--backfill-days", type=int, default=0, help="add archived ICON-EU runs (Open-Meteo Single Runs)")
    parser.add_argument("--metar-days", type=int, default=0, help="add older EDDF METAR labels from the Iowa Environmental Mesonet")
    args = parser.parse_args()
    if args.metar_days:
        from .winter import _merge_metars
        from .winter_sources import iem_metars
        end = datetime.now(UTC)
        rows = iem_metars(SourceClient(args.data_dir), end - timedelta(days=args.metar_days), end)
        print(f"METAR archive: {len(_merge_metars(Path(args.data_dir), rows))} reports after adding {len(rows)} from IEM.")
    if args.backfill_days:
        print(f"Backfilled {backfill(args.data_dir, SourceClient(args.data_dir), args.backfill_days)} archived ICON-EU runs.")
    result = evaluate(args.data_dir)
    print(json.dumps({"coverage": result["coverage"], "leads": result["leads"], "warning": result["warning"]}, indent=1))


if __name__ == "__main__":
    main()
