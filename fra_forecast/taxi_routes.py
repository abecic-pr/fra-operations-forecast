"""Taxi-route forecast for departures at FRA, learned from recorded ADS-B taxi movements.

What it says: the likely taxiways from an aircraft's current position to each runway that departures
use in an operating direction, and how long recorded aircraft took from that spot to line-up.
What it does not say: which runway was assigned. That is not published, so every possible runway is
returned; one drops out only when recorded departures passing the same spot in the same heading
almost never went there. Arrivals get no route, because their stand is not published.

The model file (models/taxi-routes-v1.json.gz) holds the taxiway network and anonymised movements,
built and evaluated by scripts/taxi_model.py. Standard library only.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import gzip
import heapq
import json
import math
from pathlib import Path
import re
import threading

from .domain import UTC, iso

MODEL_FILE = Path(__file__).resolve().parent / "models" / "taxi-routes-v1.json.gz"
EVALUATION_FILE = MODEL_FILE.with_name("taxi-routes-v1-evaluation.json")
LAT0, LON0 = 50.0333, 8.5706
KX, KY = 111_320 * math.cos(math.radians(LAT0)), 110_540
CELL = 70            # m, grid of recorded positions
DETOUR, PRIOR = 3.0, 4   # how strongly rarely used taxiways are avoided; weight of all movements against local ones
UNLIKE, SAME_AIRLINE = 1 / 12, 12 ** .5   # weight of the other aircraft size class; of the same airline
MIN_EXCLUDE, MAX_SHARE = 20, .04   # a runway is excluded below 4 % of at least 20 recorded departures
HEAVY = {"A30", "A33", "A34", "A35", "A38", "B74", "B76", "B77", "B78", "MD1", "A3S", "IL9", "A12"}
LANDED_FOR = timedelta(minutes=30)
TAKEOFF_FILE = MODEL_FILE.with_name("takeoff-v1.json")
STEPS = [k / 20 for k in range(1, 20)]   # the 5 %, 10 % … 95 % steps every span is given in
BUSINESS = re.compile(r"C(25|5\d|65|68|7[05]|L[36]0)|LJ|GL(F|EX|5T|7T)|E(35L|5[05]P|545|55P)|F(2TH|900|A[5678])|H25|HDJT|PC(12|24)|PRM1|BE|GA(5|6|7|8)C|EA50|ASTR|G(150|280)")


def xy(lon, lat):
    return (lon - LON0) * KX, (lat - LAT0) * KY


def is_heavy(aircraft_type):
    return (aircraft_type or "")[:3] in HEAVY or aircraft_type == "A310"


def size_class(aircraft_type):
    """Turnarounds differ mostly by size: wide-body, business jet, every other aircraft."""
    return "wide" if is_heavy(aircraft_type) else "business" if BUSINESS.match(aircraft_type or "") else "narrow"


def steps(values, weights=None):
    """The values at STEPS, optionally weighted."""
    rows = sorted(zip(values, weights or [1] * len(values)))
    total, out, s, k = sum(w for _, w in rows), [], 0, 0
    for v, w in rows:
        s += w
        while k < len(STEPS) and s >= STEPS[k] * total - 1e-9:
            out.append(round(v))
            k += 1
    return out


def airline(callsign):
    """Three-letter airline designator, or '' (a registration used as callsign is not an airline)."""
    c = callsign or ""
    return c[:3] if len(c) > 3 and c[:3].isalpha() and c[3].isdigit() else ""


def _angle(a, b):
    return abs((a - b + 180) % 360 - 180)


class Network:
    """Taxiways and runways as a graph. Nodes are [lon, lat]; edges are [from, to, reference, is_runway]."""

    def __init__(self, nodes, edges):
        self.lonlat = nodes
        self.p = [xy(*n) for n in nodes]
        self.g, self.grid = defaultdict(dict), defaultdict(list)
        for a, b, ref, runway in edges:
            (ax, ay), (bx, by) = self.p[a], self.p[b]
            self.g[a][b] = self.g[b][a] = (math.hypot(ax - bx, ay - by), ref, bool(runway))
        for a in self.g:
            for b, (length, _, _) in self.g[a].items():
                if a < b:
                    (ax, ay), (bx, by), n = self.p[a], self.p[b], max(1, int(length // 40))
                    for cell in {(int((ax + (bx - ax) * k / n) // 100), int((ay + (by - ay) * k / n) // 100)) for k in range(n + 1)}:
                        self.grid[cell].append((a, b))

    def snap(self, x, y, track=None):
        """Nearest edge in the direction of travel: (score, from, to, distance m)."""
        best, cx, cy = (1e9, None, None, 1e9), int(x // 100), int(y // 100)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for a, b in self.grid.get((cx + i, cy + j), ()):
                    (ax, ay), (bx, by) = self.p[a], self.p[b]
                    dx, dy = bx - ax, by - ay
                    t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
                    d = score = math.hypot(ax + t * dx - x, ay + t * dy - y)
                    if track is None:
                        ends = (a, b) if t < .5 else (b, a)
                    else:
                        off = _angle(track, math.degrees(math.atan2(dx, dy)))
                        score, ends = d + min(off, 180 - off) * .35, (b, a) if off > 90 else (a, b)
                    if score < best[0]:
                        best = (score, *ends, d)
        return best

    def turn(self, a, b, c):
        (ax, ay), (bx, by), (cx, cy) = self.p[a], self.p[b], self.p[c]
        return _angle(math.degrees(math.atan2(cy - by, cx - bx)), math.degrees(math.atan2(by - ay, bx - ax)))

    def path(self, start, goals, cost, max_turn=115):
        """Cheapest path from the directed edge ``start`` to a goal node (node → extra cost), without sharp turns."""
        heap, seen, prev = [(0, *start)], {start: 0}, {}
        while heap:
            d, a, b = heapq.heappop(heap)
            if b == -1:
                nodes, edge = [a[1]], a
                while edge in prev:
                    edge = prev[edge]
                    nodes.append(edge[1])
                return d, nodes[::-1]
            if d > seen.get((a, b), 1e18):
                continue
            if b in goals:
                heapq.heappush(heap, (d + goals[b], (a, b), -1))
            for c in self.g[b]:
                if c == a or self.turn(a, b, c) > max_turn:
                    continue
                n = d + cost(b, c)
                if n < seen.get((b, c), 1e18):
                    seen[(b, c)], prev[(b, c)] = n, (a, b)
                    heapq.heappush(heap, (n, b, c))
        return None


class Model:
    """Movement: {k: 'd'|'a', rw, od, h: heavy, al: airline, e: runway-entry node, p: [x, y, heading|-1, seconds to end, …], n: [node, seconds to end, …]}"""

    def __init__(self, data):
        self.net, self.moves, self.weight = Network(data["nodes"], data["edges"]), data["movements"], data["reception_weight"]
        self.meta = data["meta"]
        self.edges, self.entries, self.total = defaultdict(Counter), defaultdict(Counter), Counter()
        self.spots = defaultdict(list)
        for i, m in enumerate(self.moves):
            p = m["p"]
            for j in range(0, len(p), 4):
                self.spots[p[j] // CELL, p[j + 1] // CELL].append((p[j], p[j + 1], p[j + 2], p[j + 3], i))
            if m["k"] == "d":
                nodes = m["n"][::2]
                self.total[m["rw"]] += 1
                for a, b in set(zip(nodes, nodes[1:])):
                    if a >= 0 and b >= 0:
                        self.edges[m["rw"]][a, b] += 1
                if m["e"] is not None:
                    self.entries[m["rw"]][m["e"]] += 1

    def near(self, x, y, track, direction=None, kind=None, radius=70):
        """Recorded movements that passed this spot in this heading: index → (distance, seconds to end)."""
        found, cx, cy, r = {}, int(x // CELL), int(y // CELL), math.ceil(radius / CELL)
        for i in range(-r, r + 1):
            for j in range(-r, r + 1):
                for px, py, heading, rest, m in self.spots.get((cx + i, cy + j), ()):
                    move = self.moves[m]
                    if kind and move["k"] != kind or direction and move["od"] != direction:
                        continue
                    if track is not None and heading >= 0 and _angle(heading, track) > 45:
                        continue
                    d = math.hypot(px - x, py - y)
                    if d <= radius and (m not in found or d < found[m][0]):
                        found[m] = (d, rest)
        return found

    def departure_share(self, x, y, track, direction="25"):
        """Share of departures among recorded movements at this spot, or None with fewer than 10."""
        near = self.near(x, y, track, direction)
        return sum(self.moves[m]["k"] == "d" for m in near) / len(near) if len(near) >= 10 else None

    def excluded(self, x, y, track, direction):
        """The runway that recorded departures from this spot almost never used, or None."""
        centre, n = direction + "C", Counter(self.moves[m]["rw"] for m in self.near(x, y, track, direction, "d"))
        if n[centre] + n["18"] < MIN_EXCLUDE:
            return None
        share = n[centre] * self.weight[direction]
        share /= share + n["18"]
        return centre if share < MAX_SHARE else "18" if 1 - share < MAX_SHARE else None

    def time_to_line_up(self, x, y, track, runway):
        """(median, 25 %, 75 %, n) seconds of recorded departures from this spot, or None with fewer than 8."""
        rest = sorted(r for m, (_, r) in self.near(x, y, track, None, "d").items() if self.moves[m]["rw"] == runway)
        at = lambda f: rest[min(len(rest) - 1, int(f * len(rest)))]
        return (at(.5), at(.25), at(.75), len(rest)) if len(rest) >= 8 else None

    def time_to_takeoff(self, x, y, track, direction, takeoff, excluded=None):
        """{after_s: STEPS until lift-off, share: {runway: share of departures}, basis, n} over the runways in use.

        Rests on recorded departures from the same spot, then from a wider area, else on all departures from the stand."""
        runways = [r for r in (direction + "C", "18") if r != excluded]
        for radius, basis in ((70, "same_spot"), (140, "same_area"), (260, "same_area")):
            rest, own = defaultdict(list), Counter()
            for m, (_, r) in self.near(x, y, track, None, "d", radius).items():
                move = self.moves[m]
                if move["rw"] in runways:
                    rest[move["rw"]].append(r + takeoff["line_up_to_lift_off_s"][move["rw"]])
                    own[move["rw"]] += (move["od"] == direction) * (self.weight[direction] if move["rw"] != "18" else 1)
            if sum(map(len, rest.values())) >= 8 and sum(own.values()):
                share = {r: own[r] / sum(own.values()) for r in runways if rest[r] and own[r]}
                values = [(v, share[r] / len(rest[r])) for r in share for v in rest[r]]
                return {"after_s": steps(*zip(*values)), "share": {r: round(s, 2) for r, s in share.items()}, "basis": basis, "n": len(values)}
        return {"after_s": takeoff["first_signal_to_lift_off_s"][direction], "share": {}, "basis": "all_departures", "n": takeoff["departures"]}

    def route(self, x, y, track, runway, aircraft_type=None, callsign=None):
        """Node list of the most plausible route to the runway, or None away from the network."""
        score, a, b, _ = self.net.snap(x, y, track)
        if score > (150 if track is None else 80):
            return None
        for radius in (70, 140):
            local = [(m, r) for m, (_, r) in self.near(x, y, track, None, "d", radius).items() if self.moves[m]["rw"] == runway]
            if len(local) >= 8:
                break
        heavy, carrier, used, entries, n = is_heavy(aircraft_type), airline(callsign), Counter(), Counter(), 0
        for m, rest in local:
            move = self.moves[m]
            w = (1 if move["h"] == heavy else UNLIKE) * (SAME_AIRLINE if carrier and move["al"] == carrier else 1)
            n += w
            nodes = [v for v, r in zip(move["n"][::2], move["n"][1::2]) if r <= rest + 1]
            for edge in set(zip(nodes, nodes[1:])):
                used[edge] += w
            if move["e"] is not None:
                entries[move["e"]] += w
        everywhere, total = self.edges[runway], self.total[runway] or 1

        def cost(u, v):
            share = (used[u, v] + PRIOR * min(1, everywhere[u, v] / total * 4)) / (n + PRIOR)
            length, _, is_runway = self.net.g[u][v]
            return length * (1 - DETOUR * math.log(max(share, .004))) * (3 if is_runway else 1)
        known, count = self.entries[runway], sum(self.entries[runway].values()) or 1
        k = sum(entries.values())
        goals = {e: -150 * math.log((entries[e] + PRIOR * c / count) / (k + PRIOR)) for e, c in known.items() if c >= 2}
        ahead, back = self.net.path((a, b), goals, cost), None
        if track is None or ahead is None or n < 3:
            back = self.net.path((b, a), goals, cost)
        if back and (ahead is None or back[0] + (0 if track is None else 400) < ahead[0]):
            return [b, a] + back[1][1:] if back[1][0] == a else [b] + back[1]
        return [a] + ahead[1] if ahead else None

    def describe(self, nodes):
        """Path as [lat, lon] points, taxiway names in order, length in m."""
        g, names = self.net.g, []
        for a, b in zip(nodes, nodes[1:]):
            _, ref, runway = g[a].get(b, (0, None, False))
            if ref and not runway and len(ref) <= 4 and (not names or names[-1] != ref):
                names.append(ref)
        points = [self.net.p[n] for n in nodes]
        keep = simplify(points, 2)
        return {"path": [[round(self.net.lonlat[nodes[i]][1], 5), round(self.net.lonlat[nodes[i]][0], 5)] for i in keep], "taxiways": names,
                "length_m": round(sum(math.dist(p, q) for p, q in zip(points, points[1:])))}


def simplify(points, tolerance):
    """Douglas-Peucker: indices of the points to keep."""
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        (ax, ay), (bx, by) = points[i], points[j]
        dx, dy = bx - ax, by - ay
        square = dx * dx + dy * dy

        def off(p):
            t = max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / square)) if square else 0
            return math.hypot(ax + t * dx - p[0], ay + t * dy - p[1])
        k = max(range(i + 1, j), key=lambda n: off(points[n]))
        if off(points[k]) > tolerance:
            keep.add(k)
            stack += [(i, k), (k, j)]
    return sorted(keep)


_lock = threading.Lock()
_state = {"model": None, "evaluation": None, "takeoff": None}
_recent = {}   # hex → {at, x, y, phase, value}: a forecast stands until the aircraft has moved on


def load():
    with _lock:
        if _state["model"] is None:
            with gzip.open(MODEL_FILE, "rt") as f:
                _state["model"] = Model(json.load(f))
            _state["evaluation"] = json.loads(EVALUATION_FILE.read_text())
    return _state["model"]


def load_takeoff():
    if _state["takeoff"] is None:
        _state["takeoff"] = json.loads(TAKEOFF_FILE.read_text())
    return _state["takeoff"]


def gate_position(gate):
    """(x, y) of the stand with the gate's name, else of the nearest number in the same row (at most 2 away), or None.
    Z gates are the upper level of the A gates, so Z15 is the stand A15."""
    found, stands = re.fullmatch(r"([A-Z])(\d+)", gate or ""), load_takeoff()["stands"]
    if not found:
        return None
    number = int(found[2])
    for row in ("Z", "A") if found[1] == "Z" else (found[1],):
        for off in (0, 1, -1, 2, -2):
            if f"{row}{number + off}" in stands:
                return tuple(stands[f"{row}{number + off}"])
    return None


def on_taxiway(model, x, y):
    """Standing on a taxiway and not at a stand, as when holding short of the runway."""
    return model.net.snap(x, y)[3] < 25 and min(math.hypot(x - a, y - b) for a, b in load_takeoff()["stands"].values()) > 80


def _seen(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def landed_recently(row, events, now):
    """The last recorded runway event of this aircraft is a landing within the last 30 minutes."""
    own = [e for e in events if e["hex"] == row["hex"]]
    last = max(own, key=lambda e: e["seen_at"], default=None)
    return bool(last) and last["kind"] == "landing" and now - _seen(last["seen_at"]) < LANDED_FOR


def forecast(model, row, landed=False, before=None):
    """Forecast for one aircraft-0.1 row on the ground: {phase, directions}, or None on a take-off or landing roll."""
    speed, seen = row["ground_speed_kt"] or 0, row.get("runway_observation") or {}
    if seen and speed >= 30:
        if seen.get("movement") != "landing":
            return None
        landed = True
    x, y = xy(row["longitude"], row["latitude"])
    track = row["track_deg"] if speed >= 2 else None
    # The board can already show the next departure of an aircraft that is still taxiing in. Where practically no
    # recorded departure ever taxied, the position decides, and an arrival stays one until its position is typical of departures.
    operation = (row.get("board_flight") or {}).get("operation")
    share = None if landed or operation == "landing" else model.departure_share(x, y, track)
    if landed or operation == "landing" or (share is not None and share <= .02 and track is not None):
        phase = "arrival"
    elif share is not None and share >= .9:
        phase = "departure"
    elif before == "arrival" or (operation is None and share is not None and share <= .1):
        phase = "arrival"
    else:
        phase = "departure" if operation == "departure" else before or "unknown"
    # On its way out by position alone: a departure the board lists for much later is then the aircraft's next rotation.
    by_position = phase == "departure" and share is not None and share >= .9 and (track is not None or on_taxiway(model, x, y))
    # An arrival leaves again from the gate of its next departure, once the board names one.
    start, at = "position", (x, y, track)
    if phase == "arrival":
        start = gate_position((row.get("next_departure") or {}).get("gate"))
        at = start and (*start, None)
        start = "gate" if start else None
    routes, directions, takeoff = {}, {}, load_takeoff()
    for od in ("25", "07"):
        out = model.excluded(*at, od) if at else None
        directions[od] = {"excluded": out, "runways": [],
                          "takeoff": model.time_to_takeoff(*at, od, takeoff, out) if at else {"after_s": takeoff["first_signal_to_lift_off_s"][od], "share": {}, "basis": "all_departures", "n": takeoff["departures"]}}
        if not at or model.net.snap(*at[:2])[3] >= 120:
            continue
        for runway in ("18", od + "C"):
            if runway == out:
                continue
            if runway not in routes:
                nodes = model.route(*at, runway, row.get("aircraft_type"), row.get("callsign"))
                t = model.time_to_line_up(*at, runway)
                routes[runway] = nodes and len(nodes) > 1 and {**model.describe(nodes), "line_up_s": t and {"median": t[0], "from": t[1], "to": t[2], "n": t[3]}}
            if routes[runway]:
                directions[od]["runways"].append(runway)
    return {"phase": phase, "phase_from_position": by_position, "route_from": start, "size": size_class(row.get("aircraft_type")), "next_departure": row.get("next_departure"),
            "directions": directions, "routes": {k: v for k, v in routes.items() if v}}


def snapshot(aircraft_snapshot, now=None):
    """/api/taxi-routes (taxi-routes-0.1) from an /api/aircraft snapshot."""
    now, model = now or datetime.now(UTC), load()
    rows, events = [], aircraft_snapshot.get("runway_events") or []
    with _lock:
        for row in aircraft_snapshot["aircraft"]:
            if not row["on_ground"] or not row.get("fra_related"):
                continue
            x, y = xy(row["longitude"], row["latitude"])
            old, observed = _recent.get(row["hex"]), _seen(row["observed_at"])
            landed = landed_recently(row, events, now)
            fits = old and abs((observed - old["at"]).total_seconds()) < 60 and math.hypot(x - old["x"], y - old["y"]) < 80 and old["landed"] == landed and old["next"] == row.get("next_departure")
            if not fits:
                known = old["value"]["phase"] if old and old["value"] and observed - old["at"] < timedelta(minutes=15) else None
                old = _recent[row["hex"]] = {"at": observed, "x": x, "y": y, "landed": landed, "next": row.get("next_departure"), "value": forecast(model, row, landed, known)}
            if old["value"]:
                rows.append({"hex": row["hex"], "observed_at": iso(old["at"]), **old["value"]})
        for key in [k for k, v in _recent.items() if now - v["at"] > timedelta(minutes=30)]:
            del _recent[key]
    e, takeoff = _state["evaluation"], load_takeoff()
    return {"schema_version": "taxi-routes-0.1", "generated_at": iso(now), "aircraft_generated_at": aircraft_snapshot["generated_at"],
            "source_status": aircraft_snapshot["source"]["status"], "aircraft": rows,
            "model": {"version": model.meta["version"], "trained_days": model.meta["days"], "evaluation": e["summary"]},
            "turnaround": {"after_landing_s": takeoff["turnaround_s"], "same_day_share": takeoff["same_day_share"]},
            "takeoff_model": {"version": takeoff["version"], "evaluation": takeoff["evaluation"]},
            "limitations": ["The assigned runway is not published: every possible runway is listed, and none is a prediction of the assignment.",
                            "The route of an arrival starts at the gate the board lists for its next departure; without one it has no route.",
                            "Take-off times are typical times from recorded movements, not slots or clearances. Turnaround times say nothing about this particular flight.",
                            "Line-up times are the middle half of recorded taxi times from the same spot, not a schedule.",
                            "ADS-B reception on the ground has gaps; a forecast rests on the last received position.",
                            "Not for navigation or taxi clearance."]}
