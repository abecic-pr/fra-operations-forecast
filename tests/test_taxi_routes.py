from datetime import datetime, timedelta
import json
import unittest
import unittest.mock

from fra_forecast import aircraft, taxi_routes as T
from fra_forecast.domain import UTC, iso

NOW = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)


def lonlat(x, y):
    return x / T.KX + T.LON0, y / T.KY + T.LAT0


def tiny(centre=20, eighteen=20):
    """A taxiway from (0,0) east to a fork at (300,0): north-east to 25C's entry, south-east to 18's."""
    points = [(0, 0), (300, 0), (600, 150), (600, -150), (900, 150), (900, -150)]
    edges = [[0, 1, "A", 0], [1, 2, "B", 0], [1, 3, "C", 0], [2, 4, "25C", 1], [3, 5, "18", 1]]

    def move(runway, y, nodes):
        p = [v for k in range(0, 301, 50) for v in (k, 0, 90, 100 - k // 5)]
        return {"k": "d", "rw": runway, "od": "25", "p": p, "h": False, "al": "DLH", "e": nodes[2], "n": [v for n, r in zip(nodes, (100, 40, 0)) for v in (n, r)]}
    return T.Model({"nodes": [lonlat(*p) for p in points], "edges": edges, "reception_weight": {"25": 1.0, "07": 1.0}, "meta": {"version": "test", "days": 1},
                    "movements": [move("25C", 150, [0, 1, 2])] * centre + [move("18", -150, [0, 1, 3])] * eighteen})


def row(x, y, speed=10, track=90, hex_="a", board="departure", at=NOW, **more):
    lon, lat = lonlat(x, y)
    return {"hex": hex_, "callsign": "DLH1AB", "aircraft_type": "A320", "latitude": lat, "longitude": lon, "on_ground": True, "fra_related": True, "ground_speed_kt": speed,
            "track_deg": track, "observed_at": iso(at), "board_flight": board and {"operation": board}, "runway_observation": None, **more}


class TaxiRouteTests(unittest.TestCase):
    def test_every_possible_runway_is_listed_and_none_is_assigned(self):
        value = T.forecast(tiny(), row(20, 0))
        self.assertEqual(value["phase"], "departure")
        self.assertTrue(value["phase_from_position"])  # taxis where only departures were recorded
        stands = T.load_takeoff()["stands"]
        with unittest.mock.patch.dict(stands, {"A1": [20, 0]}, clear=True):
            self.assertFalse(T.forecast(tiny(), row(20, 0, speed=0))["phase_from_position"])  # at its stand
            self.assertTrue(T.forecast(tiny(), row(200, 0, speed=0))["phase_from_position"])  # holding on the taxiway
        way = value["directions"]["25"]
        self.assertEqual((way["excluded"], way["runways"], way["takeoff"]["basis"]), (None, ["18", "25C"], "same_spot"))
        self.assertEqual(way["takeoff"]["after_s"], sorted(way["takeoff"]["after_s"]))
        self.assertEqual(value["routes"]["25C"]["taxiways"], ["A", "B"])
        self.assertEqual(value["routes"]["18"]["taxiways"], ["A", "C"])
        self.assertEqual(value["routes"]["18"]["line_up_s"]["n"], 20)
        self.assertNotIn("07C", value["routes"])  # no recorded departure there: nothing is made up

    def test_runway_drops_out_only_with_enough_history(self):
        self.assertEqual(tiny(centre=0, eighteen=30).excluded(20, 0, 90, "25"), "25C")
        self.assertIsNone(tiny(centre=0, eighteen=10).excluded(20, 0, 90, "25"))

    def test_arrivals_and_rolling_aircraft_get_no_route(self):
        model = tiny()
        value = T.forecast(model, row(20, 0, board="landing"))
        self.assertEqual((value["phase"], value["routes"], value["route_from"], value["directions"]["25"]["runways"]), ("arrival", {}, None, []))
        self.assertEqual(T.forecast(model, row(20, 0), landed=True)["routes"], {})  # just landed, although the board shows its next departure
        self.assertIsNone(T.forecast(model, row(20, 0, speed=80, runway_observation={"runway": "18"})))
        self.assertEqual(T.forecast(model, row(5000, 5000, board=None))["phase"], "unknown")

    def test_position_beats_a_board_that_already_shows_the_next_departure(self):
        model = tiny()
        model.departure_share = lambda x, y, track: 0.0  # only arrivals were ever recorded here
        self.assertEqual(T.forecast(model, row(20, 0))["phase"], "arrival")
        self.assertEqual(T.forecast(model, row(20, 0, speed=0))["phase"], "departure")  # parked: the board counts
        model.departure_share = lambda x, y, track: 0.4
        self.assertEqual(T.forecast(model, row(20, 0), before="arrival")["phase"], "arrival")

    def test_arrival_with_a_known_next_departure_leaves_from_its_gate(self):
        old, model = dict(T._state), tiny()
        T._state["takeoff"] = {**T.load_takeoff(), "stands": {"A15": [20, 0]}}
        try:
            value = T.forecast(model, row(-400, 0, board="landing", next_departure={"gate": "Z16", "at": iso(NOW)}))
            self.assertEqual((value["phase"], value["route_from"], value["directions"]["25"]["runways"]), ("arrival", "gate", ["18", "25C"]))
            self.assertIsNone(T.gate_position("B3"))
            self.assertIsNone(T.gate_position(None))
        finally:
            T._state.update(old)

    def test_shipped_takeoff_times_are_tested_on_later_days(self):
        t = T.load_takeoff()
        e = t["evaluation"]
        self.assertLess(e["from_first_taxiing"]["median_error_s"], e["same_for_every_departure"]["median_error_s"])
        self.assertEqual({len(v) for v in t["turnaround_s"].values()}, {len(T.STEPS)})
        self.assertEqual([T.size_class(c) for c in ("A359", "A320", "C56X", None)], ["wide", "narrow", "business", "narrow"])

    def test_landed_recently_uses_the_last_event(self):
        event = lambda kind, minutes: {"hex": "a", "kind": kind, "seen_at": iso(NOW - timedelta(minutes=minutes))}
        self.assertTrue(T.landed_recently(row(0, 0), [event("landing", 5)], NOW))
        self.assertFalse(T.landed_recently(row(0, 0), [event("landing", 45)], NOW))
        self.assertFalse(T.landed_recently(row(0, 0), [event("landing", 20), event("departure", 2)], NOW))

    def test_snapshot_keeps_a_forecast_until_the_aircraft_moves_on(self):
        T._recent.clear()
        old = dict(T._state)
        T._state.update(model=tiny(), evaluation={"summary": {}})
        try:
            snap = lambda *rows: T.snapshot({"aircraft": list(rows), "generated_at": iso(NOW), "source": {"status": "available"}}, NOW)["aircraft"]
            first = snap(row(20, 0), row(0, 0, hex_="air", on_ground=False))
            self.assertEqual([a["hex"] for a in first], ["a"])
            later = NOW + timedelta(seconds=20)
            self.assertEqual(snap(row(60, 0, at=later))[0]["observed_at"], iso(NOW))
            self.assertEqual(snap(row(200, 0, at=later))[0]["observed_at"], iso(later))
        finally:
            T._state.update(old)
            T._recent.clear()

    def test_shipped_model_is_anonymous_and_evaluated_on_later_days(self):
        model, e = T.load(), json.loads(T.EVALUATION_FILE.read_text())
        self.assertEqual({k for m in model.moves for k in m}, {"k", "rw", "od", "p", "h", "al", "e", "n"})
        self.assertGreater(min(e["test_days"]), model.meta["last_day"])
        self.assertGreater(e["summary"]["points_on_route"], e["summary"]["points_on_route_shortest_path"])
        self.assertEqual(e["model"], model.meta)

    def test_surface_vehicles_are_not_aircraft(self):
        payload = {"now": NOW.timestamp() * 1000, "ac": [{"hex": "v", "lat": 50.03, "lon": 8.57, "alt_baro": "ground", "seen_pos": 1, "category": "C2"},
                                                        {"hex": "p", "lat": 50.03, "lon": 8.57, "alt_baro": "ground", "seen_pos": 1, "category": "A3"}]}
        self.assertEqual([r["hex"] for r in aircraft.parse(payload, NOW, aircraft.board_index(None), NOW)], ["p"])


if __name__ == "__main__":
    unittest.main()
