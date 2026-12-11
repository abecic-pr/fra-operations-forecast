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


if __name__ == "__main__":
    unittest.main()
