import json
from datetime import datetime, timedelta
import tempfile
import unittest
from pathlib import Path

from fra_forecast import aircraft
from fra_forecast.domain import UTC, iso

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

class RunwayEventTests(unittest.TestCase):
    def row(self, hex_, phase, movement, seen_at, altitude=None, runway="25C"):
        return {"hex": hex_, "callsign": "DLH1", "registration": "D-AIRY", "aircraft_type": "A321",
                "altitude_ft": altitude, "observed_at": seen_at,
                "board_flight": {"number": "LH 1", "airport": "Berlin", "at": seen_at},
                "runway_observation": {"runway": runway, "phase": phase, "movement": movement} if phase else None}

    def test_events_logged_once_and_pruned(self):
        now = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
        events = []
        rows = [self.row("a", "takeoff_roll", "departure", "2026-12-14T08:59:50Z"),
                self.row("b", "final_approach", "landing", "2026-12-14T08:59:50Z", 2500),  # too far out
                self.row("c", "final_approach", "landing", "2026-12-14T08:59:50Z", 900, "25L"),
                self.row("d", "on_runway", None, "2026-12-14T08:59:50Z"),
                self.row("e", None, None, "2026-12-14T08:59:50Z")]
        log = aircraft.record_events(rows, events, now)
        self.assertEqual([(e["hex"], e["kind"], e["runway"]) for e in log], [("a", "departure", "25C"), ("c", "landing", "25L")])
        self.assertEqual(log[0]["flight"], "LH 1")
        # The same take-off seen again in the climb is not a second event.
        later = datetime(2026, 12, 14, 9, 1, tzinfo=UTC)
        log = aircraft.record_events([self.row("a", "initial_climb", "departure", "2026-12-14T09:00:50Z")], events, later)
        self.assertEqual(len(log), 2)
        # Three hours later both have dropped out.
        log = aircraft.record_events([], events, datetime(2026, 12, 14, 12, 5, tzinfo=UTC))
        self.assertEqual(log, [])

    def test_ground_clock_survives_silence_at_the_stand_but_not_a_flight(self):
        ground, start = {}, datetime(2026, 12, 26, 10, tzinfo=UTC)
        def seen(minutes, lat=50.04, on_ground=True, events=()):
            now = start + timedelta(minutes=minutes)
            r = {"hex": "a", "latitude": lat, "longitude": 8.56, "on_ground": on_ground, "observed_at": iso(now)}
            aircraft.track_ground([r], ground, list(events), now)
            return r.get("ground_since"), r.get("ground_since_exact")
        landing = [{"hex": "a", "kind": "landing", "seen_at": iso(start)}]
        self.assertEqual(seen(2, events=landing), (iso(start), True))
        self.assertEqual(seen(100), (iso(start), True))                       # transponder off at the stand
        self.assertEqual(seen(160, lat=50.05), (iso(start + timedelta(minutes=160)), False))  # elsewhere after an hour: a new, minimum clock
        seen(170, on_ground=False)
        self.assertEqual(ground, {})

    def test_unset_callsign_is_missing_and_next_departure_comes_from_the_board(self):
        now = datetime(2026, 12, 26, 10, tzinfo=UTC)
        flight = lambda i, op, hours: {"id": i, "number": i, "operation": op, "airport": "X", "registration": "DAIEF", "gate": "A60", "scheduled_at": iso(now + timedelta(hours=hours))}
        index = aircraft.board_index({"flights": [flight("in", "landing", -.2), flight("late", "departure", 9), flight("next", "departure", 2), flight("gone", "departure", -3)]})
        payload = {"now": now.timestamp() * 1000, "ac": [{"hex": "p", "flight": "@@@@@@@@", "r": "D-AIEF", "lat": 50.03, "lon": 8.57, "alt_baro": "ground", "seen_pos": 1}]}
        r = aircraft.parse(payload, now, index, now)[0]
        self.assertIsNone(r["callsign"])
        self.assertEqual((r["next_departure"]["id"], r["next_departure"]["gate"]), ("next", "A60"))

    def test_fra_related(self):
        base = {"on_ground": False, "board_flight": None, "runway_observation": None}
        self.assertTrue(aircraft.fra_related({**base, "latitude": 50.035, "longitude": 8.55, "on_ground": True, "altitude_ft": None, "distance_nm": 1}))
        self.assertTrue(aircraft.fra_related({**base, "latitude": 50.2, "longitude": 8.9, "altitude_ft": 5000, "distance_nm": 18}))
        self.assertFalse(aircraft.fra_related({**base, "latitude": 50.2, "longitude": 8.9, "altitude_ft": 36000, "distance_nm": 18}))
        self.assertFalse(aircraft.fra_related({**base, "latitude": 49.95, "longitude": 8.64, "on_ground": True, "altitude_ft": None, "distance_nm": 5}))
        self.assertTrue(aircraft.fra_related({**base, "latitude": 51.0, "longitude": 9.0, "altitude_ft": 30000, "distance_nm": 59,
                                              "board_flight": {"number": "LH 1"}}))

    def test_short_failure_keeps_last_snapshot_with_its_time(self):
        def broken(url):
            raise OSError("HTTP Error 429")
        with tempfile.TemporaryDirectory() as folder:
            aircraft._cache.update(at=0.0, value=None)
            good = aircraft.snapshot(folder, lambda url: json.dumps(PAYLOAD).encode(), now=NOW)
            aircraft._cache["at"] -= 10  # past max_age, within keep
            self.assertIs(aircraft.snapshot(folder, broken), good)
            aircraft._cache["at"] -= 30  # past keep: the failure shows
            late = aircraft.snapshot(folder, broken)
            self.assertEqual((late["source"]["status"], late["aircraft"]), ("unavailable", []))
            aircraft._cache.update(at=0.0, value=None)


if __name__ == "__main__":
    unittest.main()
