"""Builds and evaluates the taxi-route model (fra_forecast/taxi_routes.py). Needs shapely; `network` needs pyarrow.

  python3 scripts/taxi_model.py network  WORK             taxiways from Overture Maps (OpenStreetMap)
  python3 scripts/taxi_model.py day      WORK 2026.12.09  one adsb.lol day archive (streams about 3.5 GB, keeps about 0.5 %)
  python3 scripts/taxi_model.py build    WORK DAY,DAY,…   writes the model file from these days
  python3 scripts/taxi_model.py evaluate WORK DAY         scores the model file on one unseen day
  python3 scripts/taxi_model.py takeoff  WORK DAY,… DAY,…  take-off times and turnarounds: learned from the first days, scored on the others
  python3 scripts/taxi_model.py report   WORK DAY,DAY,…   merges the scores into the evaluation file

Sources, both ODbL 1.0: adsb.lol globe_history (github.com/adsblol/globe_history_2026) and OpenStreetMap via Overture.
"""
from collections import Counter, defaultdict
import gzip
import json
import math
from multiprocessing import Pool
import os
from pathlib import Path
import pickle
import random
import re
import statistics
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fra_forecast import taxi_routes as T  # noqa: E402
from fra_forecast.aircraft import RUNWAYS  # noqa: E402

OVERTURE = "overturemaps-us-west-2/release/2026-12-16.0/theme=base/type=infrastructure/"
ARCHIVE = "https://github.com/adsblol/globe_history_2026/releases/download/{t}/{t}.tar."
NEAR = re.compile(rb",50\.0[0-6]\d*,8\.[456]\d*,")
LINES = {a + "/" + b if b else a: (p, q) for a, b, p, q in RUNWAYS}


def network(work):
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.fs as fs
    options = {"proxy_options": os.environ["HTTPS_PROXY"]} if os.environ.get("HTTPS_PROXY") else {}
    data = ds.dataset(OVERTURE, filesystem=fs.S3FileSystem(anonymous=True, region="us-west-2", **options), format="parquet")
    box = lambda k: pc.field("bbox", k)
    table = data.to_table(filter=(box("xmin") < 8.62) & (box("xmax") > 8.48) & (box("ymin") < 50.07) & (box("ymax") > 49.99) & (pc.field("subtype") == "airport"),
                          columns=["id", "geometry", "class", "source_tags"])
    (work / "network.pkl").write_bytes(pickle.dumps(table.to_pylist()))


def read_network(work):
    """Nodes, edges, and the map layer (taxiway lines with names, stand positions)."""
    from shapely import wkb
    nodes, ids, edges, layer = [], {}, {}, {"taxiways": [], "stands": []}

    def node(c):
        c = (round(c[0], 7), round(c[1], 7))
        if c not in ids:
            ids[c] = len(nodes)
            nodes.append(c)
        return ids[c]
    for r in pickle.loads((work / "network.pkl").read_bytes()):
        g, tags = wkb.loads(r["geometry"]), dict(r["source_tags"] or [])
        ref, runway = tags.get("ref"), r["class"] == "runway"
        if r["class"] == "taxiway" and "disused:aeroway" not in tags or runway and g.geom_type == "LineString":
            c = [node(p) for p in g.coords]
            for a, b in zip(c, c[1:]):
                if a != b:
                    edges[min(a, b), max(a, b)] = (ref, int(runway))
            if not runway:
                layer["taxiways"].append([ref, [[round(y, 5), round(x, 5)] for x, y in g.simplify(.00001).coords]])
        elif r["class"] == "airport_gate" and ref:
            layer["stands"].append([ref.split(";")[0].split("/")[0].strip(), round(g.y, 5), round(g.x, 5)])
    return nodes, [[a, b, *v] for (a, b), v in edges.items()], layer


# ---- one day of recorded positions → taxi movements

def _trace(raw):
    try:
        raw = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
    except (OSError, EOFError):
        return None
    if not NEAR.search(raw):
        return None
    j, out, callsign = json.loads(raw), [], None
    for p in j["trace"]:
        if len(p) > 8 and isinstance(p[8], dict) and p[8].get("flight"):
            callsign = p[8]["flight"].strip()
        lat, lon, alt = p[1], p[2], p[3]
        if 49.93 <= lat <= 50.13 and 8.3 <= lon <= 8.85 and alt is not None and (alt == "ground" or alt < 4500):
            out.append([round(j["timestamp"] + p[0], 1), lat, lon, 0 if alt == "ground" else alt, p[4], p[5], int(alt == "ground"), callsign])
    if not any(p[6] and 50.0 <= p[1] <= 50.06 and 8.48 <= p[2] <= 8.62 for p in out) or (j.get("desc") or "").lower().startswith(("ground", "vehicle")):
        return None
    return {"t": j.get("t"), "p": out}


def runway(lon, lat, track, cross=45, beyond=250):
    if track is None:
        return None
    px, py = T.xy(lon, lat)
    for ref, (a, b) in LINES.items():
        names = ref.split("/")
        for s, e, name in ((a, b, names[0]), (b, a, names[1] if len(names) > 1 else None)):
            if not name:
                continue
            (sx, sy), (ex, ey) = T.xy(*s), T.xy(*e)
            length = math.hypot(ex - sx, ey - sy)
            ux, uy = (ex - sx) / length, (ey - sy) / length
            if T._angle(track, math.degrees(math.atan2(ux, uy))) > 15:
                continue
            along, side = (px - sx) * ux + (py - sy) * uy, abs((px - sx) * uy - (py - sy) * ux)
            if -beyond <= along <= length + beyond and side <= cross:
                return name


def off_runway(ref, x, y):
    (ax, ay), (bx, by) = T.xy(*LINES[ref][0]), T.xy(*LINES[ref][1])
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + t * dx - x, ay + t * dy - y)


def movements(p):
    """(kind, runway, callsign, positions while taxiing) for each take-off and landing in one trace."""
    out, n, i = [], len(p), 0
    while i < n:
        if not p[i][6]:
            i += 1
            continue
        j = i
        while j + 1 < n and p[j + 1][6] and p[j + 1][0] - p[j][0] <= 300:
            j += 1
        seg = p[i:j + 1]
        before = p[i - 1] if i and p[i][0] - p[i - 1][0] <= 300 and not p[i - 1][6] else None
        after = p[j + 1] if j + 1 < n and p[j + 1][0] - p[j][0] <= 400 and not p[j + 1][6] else None
        rolls = [(k, r) for k, q in enumerate(seg) if (q[4] or 0) >= 45 and (r := runway(q[2], q[1], q[5]))]
        callsign, departed = next((q[7] for q in reversed(seg) if q[7]), None), False
        if after:
            name = next((r for q in p[j + 1:j + 25] if not q[6] and q[0] - after[0] < 90 and (r := runway(q[2], q[1], q[5], 150, 4000))), None) \
                or (rolls and rolls[-1][0] > len(seg) - 8 and rolls[-1][1])
            if name:
                k = next((k for k, r in rolls if r == name and k > len(seg) // 2), len(seg) - 1)
                while k > 0 and runway(seg[k - 1][2], seg[k - 1][1], seg[k - 1][5], 25, 60) == name:
                    k -= 1
                departed = True
                if k >= 3:
                    out.append(("d", name, callsign, seg[:k + 1]))
        if before and not departed:
            name = next((r for q in reversed(p[max(0, i - 12):i]) if not q[6] and before[0] - q[0] < 90 and (r := runway(q[2], q[1], q[5], 150, 6000))), None) \
                or (rolls and rolls[0][1])
            if name:
                k = 0
                while k < len(seg) and ((seg[k][4] or 0) >= 45 or runway(seg[k][2], seg[k][1], seg[k][5], 30, 60) == name):
                    k += 1
                if len(seg) - k >= 4:
                    out.append(("a", name, callsign, seg[k:]))
        i = j + 1
    return out


def match_nodes(net, body):
    """Positions → [node, time]; node -1 marks a gap that no plausible path closes."""
    plain, nodes, last, at = (lambda a, b: net.g[a][b][0] * (4 if net.g[a][b][2] else 1)), [], None, None
    for q in body:
        x, y = T.xy(q[2], q[1])
        score, a, b, d = net.snap(x, y, q[5] if (q[4] or 0) >= 2 else None)
        if score > 60 or d > 40:
            continue
        if last is None:
            nodes, last, at = [(a, q[0]), (b, q[0])], (a, b), (x, y)
            continue
        moved = math.dist((x, y), at)
        if (a, b) in (last, last[::-1]) or moved < 25:
            continue
        found = net.path(last, {a: 0}, plain)
        if found and found[0] <= moved * 1.8 + 250:
            nodes += [(v, q[0]) for v in found[1][1:]]
            if nodes[-1][0] != b:
                nodes.append((b, q[0]))
        else:
            nodes += [(-1, q[0]), (a, q[0]), (b, q[0])]
        last, at = (a, b), (x, y)
    return nodes


def day(work, date):
    tag, traces = f"v{date}-planes-readsb-prod-0", []
    url = ARCHIVE.format(t=tag)
    curl = subprocess.Popen(["bash", "-c", f'curl -sSLf --retry 3 "{url}aa"; curl -sSLf --retry 3 "{url}ab"'], stdout=subprocess.PIPE, bufsize=1 << 20)
    tar = tarfile.open(fileobj=curl.stdout, mode="r|", bufsize=1 << 20)

    def files():
        try:
            for m in tar:
                if m.isfile() and "trace_full_" in m.name:
                    yield tar.extractfile(m).read()
        except tarfile.ReadError as error:
            print(date, "archive ends early:", error)
    with Pool(3) as pool:
        traces = [t for t in pool.imap_unordered(_trace, files(), chunksize=32) if t]
    (work / f"{date}.traces.json").write_text(json.dumps(traces, separators=(",", ":")))
    print(date, len(traces), "aircraft")


def extract(work, date, net):
    rows, air = [], Counter()
    for t in json.loads((work / f"{date}.traces.json").read_text()):
        for kind, name, callsign, body in movements(t["p"]):
            if math.dist(T.xy(body[0][2], body[0][1]), T.xy(body[-1][2], body[-1][1])) >= 300:
                rows.append({"k": kind, "rw": name, "cs": callsign, "t": t["t"], "b": body, "n": match_nodes(net, body)})
        last = {}   # every take-off seen in the air, independent of reception on the ground
        for i, q in enumerate(t["p"]):
            name = None if q[6] or q[3] > 2500 else runway(q[2], q[1], q[5], 120, 1500)
            ahead = name and [z for z in t["p"][i + 1:i + 15] if z[0] - q[0] < 60]
            if ahead and ahead[-1][3] - q[3] > 400:
                air[name] += q[0] - last.get(name, -1e9) > 1200
                last[name] = q[0]
    landings = [(m["b"][0][0], m["rw"][:2]) for m in rows if m["k"] == "a"]
    keep = []
    for m in rows:
        m["od"] = m["rw"][:2]
        if m["rw"] == "18":   # direction at that time, from landings within 40 minutes
            near = [od for t, od in landings if abs(t - m["b"][-1][0]) < 2400]
            m["od"] = max(sorted(set(near)), key=near.count) if near else None
        if m["od"] and not (m["k"] == "d" and m["rw"] in ("07R", "25L")):
            keep.append(m)
    return keep, air


def _extract(args):
    work, date = args
    nodes, edges, _ = read_network(work)
    return date, *extract(work, date, T.Network(nodes, edges))


def build(work, days):
    nodes, edges, layer = read_network(work)
    net, on = T.Network(nodes, edges), defaultdict(set)
    for a, b, _, is_runway in edges:
        if is_runway:
            mid = [(net.p[a][i] + net.p[b][i]) / 2 for i in (0, 1)]
            on[min(LINES, key=lambda r: off_runway(r, *mid))] |= {a, b}
    with Pool(3) as pool:
        extracted = pool.map(_extract, [(work, d) for d in days], chunksize=1)
    out, counts = [], defaultdict(Counter)
    for _, rows, air in extracted:
        departures = [m for m in rows if m["k"] == "d"]
        for od in ("25", "07"):
            own = [m for m in departures if m["od"] == od]
            if departures and len(own) >= .9 * len(departures):
                counts[od].update({"air_c": air[od + "C"], "air_18": air["18"], "seen_c": sum(m["rw"] != "18" for m in own), "seen_18": sum(m["rw"] == "18" for m in own)})
        for m in rows:
            end, points, entry = m["b"][-1][0], [], None
            for q in m["b"]:
                x, y = (round(v) for v in T.xy(q[2], q[1]))
                p = [x, y, round(q[5]) % 360 if q[5] is not None and (q[4] or 0) >= 2 else -1, round(end - q[0])]
                if points[-4:-1] != p[:3]:
                    points += p
            path = [n for n, _ in m["n"]]
            if m["k"] == "d":
                ref = next(r for r in LINES if m["rw"] in r.split("/"))
                k = next((k for k, n in enumerate(path) if all(z in on[ref] for z in path[k:])), None)
                if k is not None:   # runway entry, only with a position received shortly before the runway
                    e, close = net.p[path[k]], [T.xy(q[2], q[1]) for q in m["b"][-12:]]
                    if any(25 < math.dist(e, c) < 220 and off_runway(ref, *c) > 40 for c in close):
                        entry = path[k]
            # no registration, address, callsign, date or clock time is kept
            row = {"k": m["k"], "rw": m["rw"], "od": m["od"], "p": points}
            if m["k"] == "d":
                row.update(h=T.is_heavy(m["t"]), al=T.airline(m["cs"]), e=entry, n=[v for n, t in m["n"] for v in (n, round(end - t))])
            out.append(row)
    random.Random(0).shuffle(out)
    weight = {od: round((c["air_c"] / max(c["seen_c"], 1)) / (c["air_18"] / max(c["seen_18"], 1)), 3) for od, c in counts.items()}
    meta = {"version": "taxi-routes-v1", "days": len(days), "first_day": min(days), "last_day": max(days), "movements": len(out), "departures": sum(m["k"] == "d" for m in out),
            "sources": ["adsb.lol globe_history (ODbL 1.0)", "OpenStreetMap via Overture Maps (ODbL 1.0)"], "licence": "ODbL 1.0"}
    body = json.dumps({"meta": meta, "reception_weight": weight, "nodes": nodes, "edges": edges, "movements": out}, separators=(",", ":")).encode()
    T.MODEL_FILE.write_bytes(gzip.compress(body, 9, mtime=0))
    target = Path(__file__).resolve().parent.parent / "public" / "data" / "frankfurt-taxiways.json"
    target.write_text(json.dumps({"source": "© OpenStreetMap contributors, via Overture Maps 2026-12-16", "licence": "ODbL 1.0", **layer}, separators=(",", ":"), ensure_ascii=False))
    print(meta, weight, T.MODEL_FILE.stat().st_size, target.stat().st_size)


def distance(net, p, nodes):
    best = 1e9
    for a, b in zip(nodes, nodes[1:]):
        (ax, ay), (bx, by) = net.p[a], net.p[b]
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(ax + t * dx - p[0], ay + t * dy - p[1]))
    return best


def evaluate(work, date):
    """From the first taxiing position (4 kt or more) of each departure, for the runway it then used."""
    model, scores = T.load(), []
    net = model.net
    plain = lambda a, b: net.g[a][b][0] * (4 if net.g[a][b][2] else 1)
    for m in _extract((work, date))[1]:
        i = next((i for i, q in enumerate(m["b"]) if (q[4] or 0) >= 4 and q[5] is not None), None)
        if m["k"] != "d" or i is None:
            continue
        q, spots = m["b"][i], [T.xy(p[2], p[1]) for p in m["b"]]
        x, y = spots[i]
        row = {"excluded": model.excluded(x, y, q[5], m["od"]), "runway": m["rw"], "taxi_s": m["b"][-1][0] - q[0]}
        later = [p for p in spots[i + 1:] if math.dist(p, (x, y)) > 100]
        if len(later) >= 4:
            goals, (_, a, b, _) = {e: 0 for e, c in model.entries[m["rw"]].items() if c >= 2}, net.snap(x, y, q[5])
            shortest = net.path((a, b), goals, plain)
            for name, nodes in (("model", model.route(x, y, q[5], m["rw"], m["t"], m["cs"])), ("shortest", shortest and [a] + shortest[1])):
                row[name] = sum(distance(net, p, nodes) <= 35 for p in later) / len(later) if nodes else 0
            t = model.time_to_line_up(x, y, q[5], m["rw"])
            row["time"] = t and t[:3]
        scores.append(row)
    (work / f"{date}.scores.json").write_text(json.dumps(scores))
    print(date, len(scores))


def runway_times(p):
    """[kind, time] of every landing and take-off seen in the air near a runway; works without reception on the ground."""
    out = []
    for i, q in enumerate(p):
        if q[6] or q[3] > 2500 or not runway(q[2], q[1], q[5], 150, 2500):
            continue
        near = [z for z in p[max(0, i - 14):i + 15] if not z[6] and abs(z[0] - q[0]) < 60]
        kind = "d" if near[-1][3] - near[0][3] > 300 else "a" if near[0][3] - near[-1][3] > 200 else None
        if kind and (not out or out[-1][0] != kind or q[0] - out[-1][1] > 1200):
            out.append([kind, q[0]])
        elif kind == "a":
            out[-1][1] = q[0]
    return out


def _takeoffs(args):
    """Departures with a lift-off time (at most 45 s without a position around it) and [class, turnaround s | None] per landing."""
    work, date = args
    departures, stays = [], []
    for t in json.loads((work / f"{date}.traces.json").read_text()):
        times = runway_times(t["p"])
        for (kind, at), after in zip(times, times[1:] + [(None, None)]):
            if kind == "a":
                stays.append((T.size_class(t["t"]), after[1] - at if after[0] == "d" else None))
        for kind, name, _, body in movements(t["p"]):
            if kind == "d" and name not in ("07R", "25L"):
                air = next((i for i, q in enumerate(t["p"]) if q[0] > body[-1][0] and not q[6]), None)
                if air and t["p"][air][0] - t["p"][air - 1][0] < 45:
                    departures.append((name, t["p"][air][0], body))
    return departures, stays


def takeoff(work, days, unseen):
    model = T.load()
    with Pool(4) as pool:
        train, test = (pool.map(_takeoffs, [(work, d) for d in part], chunksize=1) for part in (days, unseen))
    known, stays = [m for d in train for m in d[0]], [s for d in train for s in d[1]]
    first = lambda name: [at - body[0][0] for n, at, body in known if n in name]
    value = {"version": "takeoff-v1", "days": len(days), "departures": len(known), "steps": T.STEPS,
             "line_up_to_lift_off_s": {r: round(statistics.median(at - body[-1][0] for n, at, body in known if n == r)) for r in ("25C", "07C", "18")},
             "first_signal_to_lift_off_s": {od: T.steps(first((od + "C", "18"))) for od in ("25", "07")},
             "turnaround_s": {c: T.steps([s for k, s in stays if k == c and s]) for c in ("wide", "narrow", "business")},
             "same_day_share": {c: round(statistics.fmean(s is not None for k, s in stays if k == c), 2) for c in ("wide", "narrow", "business")},
             "turnarounds": {c: sum(k == c and s is not None for k, s in stays) for c in ("wide", "narrow", "business")}}

    public = Path(__file__).resolve().parent.parent / "public" / "data" / "frankfurt-taxiways.json"
    value["stands"] = {n: [round(v) for v in T.xy(lon, lat)] for n, lat, lon in json.loads(public.read_text())["stands"]}

    def score(rows):   # rows: (steps, actual)
        return {"n": len(rows), "median_error_s": round(statistics.median(abs(s[9] - a) for s, a in rows)), "mean_error_s": round(statistics.fmean(abs(s[9] - a) for s, a in rows)),
                "inside_10_90": round(statistics.fmean(s[1] <= a <= s[17] for s, a in rows), 3), "median_width_s": round(statistics.median(s[17] - s[1] for s, a in rows))}
    taxi, line_up, basis, constant = [], [], Counter(), []
    for departures, _ in test:
        for name, at, body in departures:
            i = next((i for i, q in enumerate(body) if (q[4] or 0) >= 4 and q[5] is not None), None)
            if i is None:
                continue
            q, od = body[i], name[:2]
            if name == "18":   # direction from the parallel runway used closest in time
                near = min((d for d in departures if d[0] != "18"), key=lambda d: abs(d[1] - at), default=None)
                od = near[0][:2] if near else "25"
            x, y = T.xy(q[2], q[1])
            z = model.time_to_takeoff(x, y, q[5], od, value, model.excluded(x, y, q[5], od))
            basis[z["basis"]] += 1
            taxi.append((z["after_s"], at - q[0]))
            constant.append((value["first_signal_to_lift_off_s"][od], at - q[0]))
            if len(z["share"]) == 2:
                line_up.append(z["share"].get(name, 0) >= .5)
    value["evaluation"] = {"test_days": len(unseen), "from_first_taxiing": score(taxi), "same_for_every_departure": score(constant), "basis": dict(basis), "likelier_runway_right": [sum(line_up), len(line_up)],
                           "turnaround_from_landing": {c: score([(value["turnaround_s"][c], s) for _, t in test for k, s in t if k == c and s]) for c in ("wide", "narrow", "business")}}
    T.TAKEOFF_FILE.write_text(json.dumps(value, indent=1) + "\n")
    print(json.dumps(value))


def report(work, days):
    rows = [r for d in days for r in json.loads((work / f"{d}.scores.json").read_text())]
    routes, mean = [r for r in rows if "model" in r], lambda v: statistics.fmean(v)
    timed, out = [r for r in routes if r["time"]], [r for r in rows if r["excluded"]]
    middle, gain = statistics.median(r["taxi_s"] for r in timed), [r["model"] - r["shortest"] for r in routes]
    draw = sorted(mean(random.Random(i).choices(gain, k=len(gain))) for i in range(1000))
    summary = {"test_days": len(days), "departures": len(routes), "points_on_route": round(mean(r["model"] for r in routes), 3), "points_on_route_shortest_path": round(mean(r["shortest"] for r in routes), 3),
               "line_up_error_s": round(mean(abs(r["time"][0] - r["taxi_s"]) for r in timed)), "line_up_error_s_constant": round(mean(abs(middle - r["taxi_s"]) for r in timed)),
               "exclusions": len(out), "wrong_exclusions": sum(r["excluded"] == r["runway"] for r in out)}
    detail = {"model": T.load().meta, "test_days": days, "summary": summary, "gain_95": [round(draw[25], 3), round(draw[975], 3)],
              "routes_90_percent_hit": {k: round(mean(r[k] >= .9 for r in routes), 3) for k in ("model", "shortest")},
              "time_inside_middle_half": round(mean(r["time"][1] <= r["taxi_s"] <= r["time"][2] for r in timed), 3),
              "method": "Forecast from the first taxiing position of each departure on days the model has not seen, for the runway the aircraft then used (the runway itself is not predicted). "
                        "A later received position counts as on the route within 35 m. The constant time is the median of the test departures themselves, a slightly favourable comparison."}
    T.EVALUATION_FILE.write_text(json.dumps(detail, indent=1) + "\n")
    print(json.dumps(detail, indent=1))


if __name__ == "__main__":
    command, folder, *rest = sys.argv[1:]
    folder = Path(folder)
    {"network": lambda: network(folder), "day": lambda: day(folder, rest[0]), "build": lambda: build(folder, rest[0].split(",")),
     "evaluate": lambda: evaluate(folder, rest[0]), "report": lambda: report(folder, rest[0].split(",")),
     "takeoff": lambda: takeoff(folder, rest[0].split(","), rest[1].split(","))}[command]()
