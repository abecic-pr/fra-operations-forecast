from datetime import datetime, timedelta
import tempfile
import unittest
from unittest import mock

from fra_forecast import operations_live as live
from fra_forecast.domain import UTC, iso

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
UNH = ("<p>Aktuell</p><p>BR 25 West</p><p>Betriebsrichtung seit 9. Dec., 04.33 Uhr</p>").encode()


def event(hex_, runway, minutes_ago, kind="landing"):
    return {"hex": hex_, "runway": runway, "kind": kind, "seen_at": iso(NOW - timedelta(minutes=minutes_ago))}


class ObservedDirectionTests(unittest.TestCase):
    def test_needs_enough_agreeing_movements(self):
        two = [event("a", "25C", 5), event("b", "25L", 6)]
        self.assertEqual(live.observed_direction(two, [], NOW)["status"], "too_few_movements")
        self.assertIsNone(live.observed_direction(two, [], NOW)["direction"])
        three = two + [event("c", "25R", 7, "departure")]
        self.assertEqual(live.observed_direction(three, [], NOW)["direction"], "25")

    def test_mixed_old_and_runway_18_movements(self):
        mixed = [event("a", "25C", 5), event("b", "07C", 6), event("c", "25L", 7)]
        self.assertEqual(live.observed_direction(mixed, [], NOW)["status"], "mixed")
        ignored = [event("a", "18", 2, "departure"), event("b", "18", 3, "departure"), event("c", "07C", 31), event("d", "07L", 45), event("e", "07R", 50)]
        result = live.observed_direction(ignored, [], NOW)
        self.assertEqual((result["movements"], result["direction"]), (0, None))

    def test_current_aircraft_count_once(self):
        rows = [{"hex": "a", "runway_observation": {"runway": "07C", "movement": "landing"}},
                {"hex": "b", "runway_observation": {"runway": "07R", "movement": "departure"}},
                {"hex": "c", "runway_observation": None}]
        result = live.observed_direction([event("a", "07C", 1), event("d", "07L", 2)], rows, NOW)
        self.assertEqual((result["movements"], result["direction"]), (3, "07"))


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        live._unh.update(at=0.0, value=None, error=None)

    def test_reported_and_observed_stay_separate(self):
        adsb = {"source": {"status": "available"}, "aircraft": [],
                "runway_events": [event(h, "07C", 3) for h in "abc"]}
        with tempfile.TemporaryDirectory() as root:
            value = live.snapshot(root, lambda url: UNH, adsb, NOW)
        self.assertEqual(value["reported"]["operating_direction"], "25")
        self.assertEqual(value["reported"]["status"], "live")
        self.assertEqual(value["observed"]["direction"], "07")
        self.assertEqual(value["agreement"], "differ")

    def test_failed_poll_keeps_last_value_as_stale(self):
        adsb = {"source": {"status": "unavailable"}, "aircraft": [], "runway_events": [event(h, "25C", 3) for h in "abc"]}
        with tempfile.TemporaryDirectory() as root:
            live.snapshot(root, lambda url: UNH, adsb, NOW)
            live._unh["at"] = 0.0
            def broken(url):
                raise OSError("down")
            value = live.snapshot(root, broken, adsb, NOW)
        self.assertEqual(value["reported"]["status"], "stale")
        self.assertEqual(value["observed"]["status"], "adsb_unavailable")
        self.assertEqual(value["agreement"], "unknown")

    def test_value_is_polled_again_after_the_instance_was_paused(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return UNH
        with tempfile.TemporaryDirectory() as root, mock.patch.object(live.time, "monotonic", return_value=5.0):
            with mock.patch.object(live.time, "time", return_value=1000.0):
                live.reported_direction(root, fetch, NOW)
                live.reported_direction(root, fetch, NOW)
            self.assertEqual(len(calls), 1)
            with mock.patch.object(live.time, "time", return_value=1000.0 + 12 * 60):
                live.reported_direction(root, fetch, NOW)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
