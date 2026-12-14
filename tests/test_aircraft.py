import json
from datetime import datetime
import tempfile
import unittest
from pathlib import Path

from fra_forecast import aircraft
from fra_forecast.domain import UTC

NOW = datetime(2026, 12, 11, 20, 0, tzinfo=UTC)
TRAFFIC = {"generated_at": "2026-12-11T19:55:00Z", "flights": [
    {"id": "arrivals:1", "number": "EY 124", "operation": "landing", "airport": "Abu Dhabi", "scheduled_at": "2026-12-11T20:10:00Z", "estimated_at": None},
    {"id": "arrivals:2", "number": "EY 124", "operation": "landing", "airport": "Abu Dhabi", "scheduled_at": "2026-12-12T20:10:00Z", "estimated_at": None},
    {"id": "departures:3", "number": "LH 035", "operation": "departure", "airport": "Paris", "scheduled_at": "2026-12-11T19:40:00Z", "estimated_at": "2026-12-11T19:50:00Z"},
    {"id": "departures:4", "number": "ZZ 1", "operation": "departure", "airport": "Nowhere", "scheduled_at": "2026-12-11T20:00:00Z", "estimated_at": None}]}
PAYLOAD = {"now": NOW.timestamp() * 1000, "ac": [
    {"hex": "a", "flight": "ETD124  ", "lat": 50.03, "lon": 8.57, "alt_baro": 2400, "gs": 150, "track": 250.0, "seen_pos": 1.5, "baro_rate": -700},
    {"hex": "b", "flight": "DLH35", "lat": 50.0, "lon": 8.5, "alt_baro": "ground", "gs": 0, "seen_pos": 3},
    {"hex": "c", "flight": "DLH7PV", "lat": 50.1, "lon": 8.6, "alt_baro": 9000, "track": 90, "seen_pos": 0},
    {"hex": "d", "flight": "OLD1", "lat": 50.1, "lon": 8.6, "alt_baro": 9000, "seen_pos": 120},
    {"hex": "e", "flight": "NOPOS"}]}


class AircraftTests(unittest.TestCase):
    def test_parse_matches_exact_callsign_and_drops_stale_positions(self):
        rows = aircraft.parse(PAYLOAD, NOW, aircraft.board_index(TRAFFIC), NOW)
        by_hex = {r["hex"]: r for r in rows}
        self.assertEqual(set(by_hex), {"a", "b", "c"})
        self.assertEqual(by_hex["a"]["board_flight"]["id"], "arrivals:1")  # nearest day, not tomorrow's
        self.assertEqual(by_hex["a"]["observed_at"], "2026-12-11T19:59:58Z")
        self.assertEqual(by_hex["b"]["board_flight"]["number"], "LH 035")  # leading zeros
        self.assertTrue(by_hex["b"]["on_ground"])
        self.assertIsNone(by_hex["b"]["altitude_ft"])
        self.assertIsNone(by_hex["c"]["board_flight"])  # alphanumeric callsign stays unmatched
        self.assertNotIn("assigned_runway", by_hex["a"])

    def test_snapshot_reports_failure_without_inventing_aircraft(self):
        aircraft._cache.update(at=0.0, value=None)
        with tempfile.TemporaryDirectory() as folder:
            def broken(url):
                raise OSError("blocked")
            result = aircraft.snapshot(folder, broken, now=NOW)
            self.assertEqual(result["source"]["status"], "unavailable")
            self.assertEqual(result["aircraft"], [])
            Path(folder, "traffic.json").write_text(json.dumps(TRAFFIC))
            result = aircraft.snapshot(folder, lambda url: json.dumps(PAYLOAD).encode(), now=NOW)
            self.assertEqual(result["source"]["status"], "available")
            self.assertEqual({a["board_flight"]["id"] for a in result["aircraft"] if a["board_flight"]}, {"arrivals:1", "departures:3"})
        aircraft._cache.update(at=0.0, value=None)

    def test_registration_match_respects_flight_state_and_time(self):
        traffic = {"flights": [
            {"id": "arrivals:9", "number": "LH 900", "operation": "landing", "registration": "DAIJE", "scheduled_at": "2026-12-11T20:05:00Z"},
            {"id": "departures:9", "number": "LH 901", "operation": "departure", "registration": "DAIJE", "scheduled_at": "2026-12-11T21:30:00Z"},
            {"id": "departures:8", "number": "LH 801", "operation": "departure", "registration": "DAICS", "scheduled_at": "2026-12-11T23:30:00Z"}]}
        index = aircraft.board_index(traffic)
        landing = aircraft.match("DLH33C", index, NOW, "D-AIJE", "landing", False)
        self.assertEqual((landing["id"], landing["matched_by"]), ("arrivals:9", "registration"))
        # On the ground 5 min before its scheduled landing: landed early, taxiing in.
        self.assertEqual(aircraft.match("DLH33C", index, NOW, "D-AIJE", None, True)["id"], "arrivals:9")
        later = aircraft.match("DLH33C", index, NOW.replace(hour=21), "D-AIJE", None, True)
        self.assertEqual(later["id"], "departures:9")  # an hour after landing: its next departure
        # Climbing away: the next rotation 3.5 h later is not this flight.
        self.assertIsNone(aircraft.match("CFG4HM", index, NOW, "D-AICS", "departure", False))

    def test_runway_observation_from_position_and_track(self):
        def at(designator, metres):
            """Point on a runway's centre line, ``metres`` from its first end towards the second (negative: before it)."""
            first, second, a, b = next(r for r in aircraft.RUNWAYS if designator in (r[0], r[1]))
            start, end = (a, b) if designator == first else (b, a)
            (sx, sy), (ex, ey) = aircraft._xy(*start), aircraft._xy(*end)
            f = metres / ((ex - sx) ** 2 + (ey - sy) ** 2) ** .5
            lon, lat = start[0] + (end[0] - start[0]) * f, start[1] + (end[1] - start[1]) * f
            return lat, lon
        on_25c = aircraft.runway_observation(*at("25C", 1500), 249, 140, None, True, None, "departure")
        self.assertEqual((on_25c["runway"], on_25c["phase"]), ("25C", "takeoff_roll"))
        on_25l = aircraft.runway_observation(*at("25L", 1500), 249, 140, None, True, None)
        self.assertEqual((on_25l["runway"], on_25l["phase"]), ("25L", "on_runway"))  # parallel 07C/25C is not chosen
        final = aircraft.runway_observation(*at("25C", -6000), 249, 150, 2300, False, -800)
        self.assertEqual((final["runway"], final["phase"]), ("25C", "final_approach"))
        climb = aircraft.runway_observation(*at("18", 4000 + 3000), 180, 210, 2400, False, 1800)
        self.assertEqual((climb["runway"], climb["phase"]), ("18", "initial_climb"))
        self.assertIsNone(aircraft.runway_observation(*at("25C", 1500), 340, 140, None, True, None))  # crossing, not aligned
        self.assertIsNone(aircraft.runway_observation(*at("25C", 1500), 249, 15, None, True, None))  # taxiing
        self.assertIsNone(aircraft.runway_observation(*at("25C", -6000), 249, 450, 35000, False, 0))  # overflight

if __name__ == "__main__":
    unittest.main()
