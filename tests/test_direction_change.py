from datetime import datetime, timezone
import unittest

from fra_forecast import direction_change as D

NOW = datetime(2026, 12, 22, 8, 10, tzinfo=timezone.utc).timestamp()
MODEL = {**D.load(), "error_paths_kt": [[0.0] * 40]}


def steady(speed, wind_from, start=NOW - 7800, hours=30):
    base = start // 3600 * 3600
    return [(base + 3600 * k, speed, wind_from) for k in range(hours)]


def run(series, direction, observations=(), now=NOW, **k):
    return D.forecast(series, observations, direction, now - 60, now, model=MODEL, **k)


class DirectionChange(unittest.TestCase):
    def test_tailwind_sign(self):
        self.assertAlmostEqual(D.tailwind(10, 70), 10)
        self.assertAlmostEqual(D.tailwind(10, 250), -10)

    def test_strong_tailwind_forces_the_change_and_headwind_keeps_the_direction(self):
        z = run(steady(8, 70), "25")
        self.assertEqual((z["to"], z["alert"]), ("07", True))
        self.assertGreater(z["probability"], .99)
        self.assertLess(run(steady(8, 250), "25")["probability"], .05)

    def test_25_is_kept_longer_than_07_in_the_same_tailwind(self):
        self.assertGreater(run(steady(1.5, 250), "07", hours=3)["probability"], 2 * run(steady(1.5, 70), "25", hours=3)["probability"])

    def test_hours_sum_to_the_probability_and_span_is_ordered(self):
        z = run(steady(3, 70), "25")
        self.assertAlmostEqual(sum(p for _, p in z["by_hour"]), z["probability"])
        self.assertLessEqual(z["probability"], 1)
        self.assertTrue(NOW <= z["from"] <= z["middle"] < z["until"])

    def test_no_change_is_dated_into_the_night_closure(self):
        hours = {datetime.fromtimestamp(t, D.BERLIN).hour for t, _ in run(steady(3, 70), "25")["by_hour"]}
        self.assertFalse(hours & {23, 0, 1, 2, 3, 4})

    def test_only_measurements_available_at_issue_count(self):
        series, late = steady(4, 70), [(NOW - 600, 30.0, 250.0), (NOW + 600, 30.0, 250.0)]
        self.assertEqual(run(series, "25", late), run(series, "25"))
        early = [(NOW // 600 * 600 - 600 * k, 6.0, 250.0) for k in range(3, 8)]
        self.assertLess(run(series, "25", early)["probability"], run(series, "25")["probability"])

    def test_missing_wind_gives_no_forecast(self):
        self.assertIsNone(run([], "25"))
        self.assertIsNone(run([(t, None, None) for t, _, _ in steady(4, 70)], "25"))
        self.assertIsNone(run(steady(4, 70), None))


if __name__ == "__main__":
    unittest.main()
