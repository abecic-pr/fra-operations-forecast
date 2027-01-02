"""How far back do Open-Meteo's forecast archives reach for FRA? A small probe before planning more training data.

Checks three archives with as few requests as possible (binary search on the first available day,
then spot checks for gaps):
  single      Single Runs API: one specific model run (needed for 6-12 h lead training)
  historical  Historical Forecast API: the first hours of each run stitched together (short lead only)
  previous    Previous Runs API: what we train on today (newest run, 1 and 2 days earlier)
For the single-run models it also checks which run hours (00, 03, ... 21 UTC) exist, how many forecast
hours a run has, which variables are served, and whether several locations fit in one request.

Nothing is trained; results go to data/archive-probe.json and the console.

    python -m fra_forecast.archive_probe --data-dir data
"""

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import urlencode

from .domain import UTC, iso
from .sources import SourceClient, write_json

LAT, LON = 50.0259, 8.5213     # DWD 01420 Frankfurt/Main, the test station
URLS = {"single": "https://single-runs-api.open-meteo.com/v1/forecast",
        "historical": "https://historical-forecast-api.open-meteo.com/v1/forecast",
        "previous": "https://previous-runs-api.open-meteo.com/v1/forecast"}
MODELS = {"single": ("icon_d2", "icon_eu", "ecmwf_ifs025", "gfs_global"),
          "historical": ("icon_seamless", "icon_d2", "ecmwf_ifs025", "gfs_seamless"),
          "previous": ("icon_seamless", "ecmwf_ifs025", "gfs_seamless")}
VARIABLES = ("temperature_2m", "dew_point_2m", "precipitation", "snowfall", "weather_code", "cloud_cover")
EARLIEST = date(2020, 1, 1)


class Probe:
    def __init__(self, client, progress=print):
        self.client, self.progress, self.requests, self.seen = client, progress, 0, {}

    def ask(self, url):
        """JSON response, or None if the archive answers 'not available' (HTTP 400/404). Waits out rate limits."""
        if url in self.seen:
            return self.seen[url]
        for attempt in range(6):
            try:
                self.requests += 1
                data, _ = self.client.json("archive_probe", url, immutable=True)
                break
            except HTTPError as exc:
                if exc.code in (400, 404):
                    data = None
                    break
                if exc.code != 429 or attempt == 5:
                    raise
                self.progress("  rate limited by Open-Meteo, waiting 90 s …", flush=True)
                time.sleep(90)
        self.seen[url] = data
        return data

    def url(self, kind, model, day, hours=6, variables=("temperature_2m",), lat=LAT, lon=LON, run_hour=0):
        params = {"latitude": lat, "longitude": lon, "models": model, "timezone": "UTC"}
        if kind == "single":
            params.update(run=f"{day:%Y-%m-%d}T{run_hour:02d}:00", forecast_hours=hours, hourly=",".join(variables))
        elif kind == "historical":
            params.update(start_date=str(day), end_date=str(day), hourly=",".join(variables))
        else:
            params.update(start_date=str(day), end_date=str(day), hourly=",".join(f"{v}_previous_day1" for v in variables))
        return URLS[kind] + "?" + urlencode(params)

    def available(self, kind, model, day, run_hour=0):
        data = self.ask(self.url(kind, model, day, run_hour=run_hour))
        if not data:
            return False
        hourly = data.get("hourly") or {}
        return any(v is not None for k, v_list in hourly.items() if k != "time" for v in (v_list or []))

    def earliest(self, kind, model, latest):
        """First day with data, assuming the archive is continuous from there (gaps are spot-checked after)."""
        if not self.available(kind, model, latest):
            return None
        lo, hi = EARLIEST, latest
        if self.available(kind, model, lo):
            return lo
        while (hi - lo).days > 1:
            mid = lo + (hi - lo) // 2
            if self.available(kind, model, mid):
                hi = mid
            else:
                lo = mid
        return hi

    def gaps(self, kind, model, first, latest):
        """Spot checks on 15 Jan and 15 Dec of each winter inside the range: days without data."""
        checks = [date(y, m, 15) for y in range(first.year, latest.year + 1) for m in (1, 12)]
        return [str(d) for d in checks if first < d < latest and not self.available(kind, model, d)]

    def single_details(self, model, day):
        runs = [h for h in range(0, 24, 3) if self.available("single", model, day, run_hour=h)]
        data = self.ask(self.url("single", model, day, hours=72, variables=VARIABLES)) or {}
        hourly = data.get("hourly") or {}
        lead = max((i + 1 for i, v in enumerate(hourly.get("temperature_2m") or []) if v is not None), default=0)
        variables = [v for v in VARIABLES if any(x is not None for x in hourly.get(v) or [])]
        two = self.ask(self.url("single", model, day, lat=f"{LAT},50.0900", lon=f"{LON},8.7862"))
        return {"run_hours_utc": runs, "forecast_hours": lead, "variables": variables,
                "multi_location": isinstance(two, list) and len(two) == 2}


def estimate(first, latest, run_hours, stations=25):
    """Requests for 6-12 h lead training: one request per run (all stations together), cold months only."""
    days = sum(1 for k in range((latest - first).days + 1) if (first + timedelta(days=k)).month in (10, 11, 12, 1, 2, 3, 4))
    runs = days * len([h for h in run_hours if h % 6 == 0])
    return {"cold_season_days": days, "runs_00_06_12_18": runs, "requests": runs,
            "weighted_calls_approx": runs * stations,
            "note": "Open-Meteo counts each location as a call: about 10,000 per day on the free tier, so this takes several days with resume."}


def run(data_dir, progress=print, today=None):
    client = SourceClient(Path(data_dir) / "archive_probe")
    probe = Probe(client, progress)
    latest = (today or datetime.now(UTC).date()) - timedelta(days=7)
    result = {"checked_at": iso(datetime.now(UTC)), "location": {"station": "01420", "latitude": LAT, "longitude": LON},
              "latest_checked": str(latest), "archives": {}}
    for kind, models in MODELS.items():
        for model in models:
            progress(f"{kind:10} {model:14} …", flush=True)
            try:
                first = probe.earliest(kind, model, latest)
                entry = {"first_day": str(first) if first else None}
                if first:
                    entry["winters"] = sorted({(d.year if d.month >= 7 else d.year - 1) for d in
                                               (first + timedelta(days=k) for k in range(0, (latest - first).days + 1, 30))
                                               if d.month in (11, 12, 1, 2)})
                    entry["gaps_spot_checked"] = probe.gaps(kind, model, first, latest)
                    if kind == "single":
                        entry.update(probe.single_details(model, latest))
                        entry["lead_training_estimate"] = estimate(max(first, date(first.year, 1, 1)), latest, entry["run_hours_utc"])
            except HTTPError as exc:
                entry = {"error": str(exc)}
            result["archives"].setdefault(kind, {})[model] = entry
            progress(f"{kind:10} {model:14} {summary_line(entry)}", flush=True)
    result["requests"] = probe.requests
    result["recommendation"] = recommend(result["archives"])
    write_json(Path(data_dir) / "archive-probe.json", result)
    return result


def summary_line(entry):
    if entry.get("error"):
        return f"error: {entry['error']}"
    if not entry.get("first_day"):
        return "not available"
    parts = [f"from {entry['first_day']}", f"winters {entry.get('winters')}"]
    if entry.get("gaps_spot_checked"):
        parts.append(f"gaps {entry['gaps_spot_checked']}")
    if "run_hours_utc" in entry:
        parts.append(f"runs {entry['run_hours_utc']} · {entry['forecast_hours']} h · vars {entry['variables']} · "
                     f"multi-location {entry['multi_location']}")
    return " · ".join(parts)


def recommend(archives):
    single = {m: e for m, e in archives.get("single", {}).items() if e.get("first_day")}
    icon = [m for m in ("icon_d2", "icon_eu") if m in single and {"precipitation", "temperature_2m", "dew_point_2m"} <= set(single[m].get("variables", []))]
    if not icon:
        return "No ICON single runs with the needed variables: 6-12 h lead training is not possible from this archive."
    best = min(icon, key=lambda m: single[m]["first_day"])
    others = [f"{m} from {single[m]['first_day']}" for m in ("gfs_global", "ecmwf_ifs025") if m in single]
    return (f"Lead training: ICON single runs from {best} (from {single[best]['first_day']}). "
            f"GFS/ECMWF single runs: {', '.join(others) or 'none'}. "
            "Live uses icon_seamless (ICON-D2 first, then ICON-EU); icon_d2 matches the first 48 h best.")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    result = run(args.data_dir)
    print(f"{result['requests']} requests. {result['recommendation']}")
    print(f"Written: {Path(args.data_dir) / 'archive-probe.json'}")


if __name__ == "__main__":
    main()
