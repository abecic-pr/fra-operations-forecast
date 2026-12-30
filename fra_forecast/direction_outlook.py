"""Outlook for the operating direction (07/25) at Frankfurt over 4 days, hour by hour.

ECMWF wind is mapped to the airport station. A logistic model then gives the chance that 07 is in use in an hour, from that wind,
the direction in use when the run came out and the lead time. It is an outlook and raises no alert: the tested warning for the
next 24 hours stays in direction_change.py.

Built and evaluated by scripts/direction_outlook_model.py, limits in docs/direction-outlook.md.
"""
from functools import lru_cache
import json
import math
from pathlib import Path
import urllib.error
import urllib.request

from .direction_change import HOUR, iso, operating, tailwind, _unix

MODEL = Path(__file__).with_name("models") / "direction-outlook-v1.json"
BUCKET = "https://openmeteo.s3.amazonaws.com/"  # Open-Meteo's open data on AWS: ECMWF runs as published, no daily request limit
ECMWF = "data_run/ecmwf_ifs025/"
CELL = 560, 754  # 50.00 N, 8.50 E in the 0.25 degree grid
KT, HORIZON_H, KEEP_S = 1.943844, 96, 14 * HOUR


@lru_cache(maxsize=1)
def load():
    return json.loads(MODEL.read_text())


class Ranges:
    """The part of a file system that omfiles needs, over HTTP range requests."""
    async_impl = False

    def _get(self, path, headers, method="GET"):
        request = urllib.request.Request(BUCKET + path, headers=headers, method=method)
        try:
            return urllib.request.urlopen(request, timeout=10)
        except urllib.error.HTTPError:
            raise
        except OSError:  # a reset connection, seen in 2 of 356 archived runs
            return urllib.request.urlopen(request, timeout=10)

    def size(self, path):
        with self._get(path, {}, "HEAD") as r:
            return int(r.headers["Content-Length"])

    def cat_file(self, path, start=None, end=None, **_):
        with self._get(path, {"Range": f"bytes={start}-{end - 1}"}) as r:
            return r.read()
    _size, _cat_file = size, cat_file


def _json(path):
    with urllib.request.urlopen(BUCKET + path, timeout=10) as r:
        return json.load(r)


def read_run(path):
    """One ECMWF run at the airport's grid cell: {run, published, times, u, v}, wind in m/s."""
    import omfiles
    import numpy as np
    meta, out = _json(path + "meta.json"), []
    for c in "uv":
        reader = omfiles.OmFileReader.from_fsspec(Ranges(), path + f"wind_{c}_component_10m.om")
        if tuple(reader.shape[:2]) != (721, 1440):
            raise ValueError("ECMWF grid has changed")
        out.append(np.array(reader[CELL[0], CELL[1], :]).ravel().tolist())
    return {"run": meta["reference_time"], "published": meta["created_at"], "times": meta["valid_times"], "u": out[0], "v": out[1]}


def fetch(known=None):
    """The newest published run, or `known` if it still is the newest."""
    run = _json(ECMWF + "latest.json")["reference_time"]
    if known and known["run"] == run:
        return known
    try:
        return read_run(f"{ECMWF}{run[:4]}/{run[5:7]}/{run[8:10]}/{run[11:13]}{run[14:16]}Z/")
    except (ImportError, RuntimeError) as exc:  # omfiles missing, or its own reading error
        raise ValueError(f"ECMWF run not readable: {exc}") from exc


def hourly(run):
    """{hour start: tailwind on 25 in kt, mean of the hour} from the 3-hourly wind components."""
    points = [(_unix(t), u * KT, v * KT) for t, u, v in zip(run["times"], run["u"], run["v"]) if math.isfinite(u) and math.isfinite(v)]
    at = {}
    for (t, u, v), (t2, u2, v2) in zip(points, points[1:]):
        for k in range(round((t2 - t) / HOUR) + 1):
            f = k * HOUR / (t2 - t)
            a, b = u + (u2 - u) * f, v + (v2 - v) * f
            at[t + k * HOUR] = tailwind(math.hypot(a, b), math.degrees(math.atan2(-a, -b)) % 360)
    return {t: (w + at[t + HOUR]) / 2 for t, w in at.items() if t + HOUR in at}


def features(wind, t, lead_h, direction):
    """Wind now and over the last 6 hours, each also growing weaker with lead time; the direction in use fades over a day."""
    past = [wind[t - HOUR * k] for k in range(7) if t - HOUR * k in wind]
    now, before, far = wind[t], sum(past) / len(past), lead_h / HORIZON_H
    return [now, before, now * far, before * far, (1 if direction == "07" else -1) * math.exp(-lead_h / 24)]


def build(run, direction, now, model=None):
    """Hours from now to 96 h after publication. `direction` is the one in use now; tailwinds are for 25."""
    model = model or load()
    wind, published, (slope, offset), out = hourly(run), _unix(run["published"]), model["calibration"], []
    for t in sorted(wind):
        lead = (t - published) / HOUR
        if t + HOUR <= now or lead >= HORIZON_H:
            continue
        lead = max(0.0, lead)
        middle, scale = slope * wind[t] + offset, model["error_kt"][0] + model["error_kt"][1] * lead / HORIZON_H
        z = model["intercept"] + sum(c * v for c, v in zip(model["coefficients"], features(wind, t, lead, direction)))
        low80, low50, high50, high80 = (round(middle + scale * q, 1) for q in model["error_quantiles"])
        out.append({"from": iso(t), "operating": operating(t), "chance_07": round(1 / (1 + math.exp(-max(-60, min(60, z)))), 3) if operating(t) else None,
                    "tailwind_25_kt": round(middle, 1), "range_80_kt": [low80, high80], "range_50_kt": [low50, high50], "lead_day": min(4, int(lead // 24) + 1)})
    return {"run": run["run"], "published_at": run["published"], "horizon_hours": HORIZON_H, "hours": out, "tested": model["evaluation"]["by_day"]} if out else None
