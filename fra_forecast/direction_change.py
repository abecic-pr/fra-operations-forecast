"""Probability and time of the next change of the operating direction (07/25) at Frankfurt.

A logistic model gives, for every hour, the chance that the direction in use is given up, from the
tailwind on that direction. It was learned from recorded landings and take-offs. The forecast wind is
first mapped to the airport station, corrected with the last hour of measurements, and then run with
recorded forecast errors, so the result carries the uncertainty of the weather forecast.

Built and evaluated by scripts/direction_change_model.py, limits in docs/direction-change-model.md.
"""
from datetime import datetime, timezone
from functools import lru_cache
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

MODEL = Path(__file__).with_name("models") / "direction-change-v1.json"
BERLIN = ZoneInfo("Europe/Berlin")
HOUR = 3600
AXIS = math.radians(250)
ALERT = 0.7  # chosen on October 2026, before the test period was scored


@lru_cache(maxsize=1)
def load(path=MODEL):
    return json.loads(Path(path).read_text())


def tailwind(speed, wind_from):
    """Tailwind in kt while 25 is in use; negative is headwind. For 07 the sign flips."""
    return -speed * math.cos(math.radians(wind_from) - AXIS)


def crosswind(speed, wind_from):
    return speed * math.sin(math.radians(wind_from) - AXIS)


def operating(t):
    """Night closure 23:00-05:00 local time: no movement shows the direction."""
    return 5 <= datetime.fromtimestamp(t, BERLIN).hour < 23


def features(wind, hour, direction, night):
    """`wind` maps an hour start to (tailwind on 25, crosswind), both means over that hour."""
    near = [wind.get(hour + HOUR * k) for k in (-1, 0, 1, 2)]
    if near[1] is None:
        return None
    near = [w if w is not None else near[1] for w in near]
    a = [w[0] if direction == "25" else -w[0] for w in near]
    now, ahead, on07 = (a[0] + a[1]) / 2, (a[2] + a[3]) / 2, float(direction == "07")
    return [now, ahead, max(now, 0) * max(ahead, 0) / 4, on07, on07 * now, float(night), float(night) * now, near[1][1]]


def chance(model, x):
    z = model["intercept"] + sum(c * v for c, v in zip(model["coefficients"], x))
    return 1 / (1 + math.exp(-max(-60, min(60, z))))


def calibrated(model, series):
    """[(time, speed_kt, from_deg)] hourly forecast -> [(time, tailwind on 25, crosswind)] at the station."""
    (a, b), (c, d) = model["calibration"]
    return [(t, a * tailwind(s, f) + b, c * crosswind(s, f) + d) for t, s, f in series
            if s is not None and f is not None and math.isfinite(s) and math.isfinite(f)]


def _at(points, t):
    if t <= points[0][0]:
        return points[0][1]
    for p, q in zip(points, points[1:]):
        if p[0] <= t <= q[0]:
            return p[1] + (q[1] - p[1]) * (t - p[0]) / (q[0] - p[0])
    return points[-1][1]


def recent_error(points, observations, now, delay=1200):
    """Forecast minus station over the last hour that was available at `now` (10-minute means)."""
    last = math.floor((now - delay) / 600) * 600
    w = [(t, tailwind(s, f)) for t, s, f in observations if last - 3000 <= t <= last and t >= points[0][0] - 1800]
    return _at(points, sum(t for t, _ in w) / len(w)) - sum(v for _, v in w) / len(w) if len(w) >= 3 else 0.0


def forecast(series, observations, direction, last_movement, now, hours=24, model=None):
    """First change of `direction` after `now`. Times are Unix seconds, wind in kt. None without usable wind."""
    model = model or load()
    points = calibrated(model, series)
    if len(points) < 2 or direction not in ("07", "25"):
        return None
    base, error, tau = math.floor(now / HOUR) * HOUR, recent_error(points, observations, now), model["error_decay_h"]
    mean = {p[0]: ((p[1] + q[1]) / 2, abs(p[2] + q[2]) / 2) for p, q in zip(points, points[1:]) if q[0] - p[0] == HOUR}
    paths = []
    for path in model["error_paths_kt"]:
        paths.append({t: (w[0] - error * math.exp(-max(0, t - base) / HOUR / tau) - path[int(min(len(path) - 1, max(0, (t - base) // HOUR)))], w[1])
                      for t, w in mean.items()})
    stay, seen, out = [1.0] * len(paths), last_movement, []
    for t in (base + HOUR * k for k in range(hours)):
        if t not in mean or not operating(t):
            continue
        night, seen, total = t - seen > 2 * HOUR, t + HOUR, 0.0
        for i, wind in enumerate(paths):
            p = chance(model, features(wind, t, direction, night))
            total += stay[i] * p
            stay[i] *= 1 - p
        out.append((t, total / len(paths)))
    if not out:
        return None
    probability = sum(p for _, p in out)

    def quantile(q):
        s = 0.0
        for t, p in out:
            s += p
            if s >= q * probability:
                return t
        return out[-1][0]
    return {"to": "07" if direction == "25" else "25", "probability": probability, "alert": probability >= ALERT,
            "by_hour": out, "from": max(quantile(.1), now), "middle": max(quantile(.5), now), "until": quantile(.9) + HOUR,
            "tailwind_kt": {t: w[0] - error * math.exp(-max(0, t - base) / HOUR / tau) for t, w in mean.items()}}
