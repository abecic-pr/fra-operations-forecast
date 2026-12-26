from datetime import datetime, timezone
import json
import unittest
from unittest.mock import patch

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


class Snapshot(unittest.TestCase):
    OPS = {"reported": {"operating_direction": "25", "since": "2026-12-21T05:00:00Z"}, "observed": {"direction": "25"}}

    def setUp(self):
        for store, key, empty in ((D._wind, "series", None), (D._ensemble, "members", None), (D._station, "rows", [])):
            store.update({"at": None, "tried": None, "error": None, key: empty})

    def client(self, speed=8, wind_from=70, fail=False, lat=D.GRID_POINT[0], ensemble=None):
        class Fake:
            calls = 0

            def json(self, source, url):
                if "ensemble" in source:
                    if ensemble is None:
                        raise OSError("ensemble offline")
                    times = [t for t, _, _ in steady(0, 0)]
                    hourly = {"time": [D.iso(t)[:16] for t in times]}
                    for k, m in enumerate(D.MEMBERS):
                        hourly["wind_speed_10m" + m], hourly["wind_direction_10m" + m] = [ensemble[k][0]] * len(times), [ensemble[k][1]] * len(times)
                    return {"latitude": lat, "longitude": D.GRID_POINT[1], "hourly_units": {"wind_speed_10m": "kn"}, "hourly": hourly}, {}
                Fake.calls += 1
                if fail:
                    raise OSError("HTTP Error 429")
                times = [t for t, _, _ in steady(speed, wind_from)]
                return {"latitude": lat, "longitude": D.GRID_POINT[1], "hourly_units": {"wind_speed_10m": "kn"},
                        "hourly": {"time": [D.iso(t)[:16] for t in times], "wind_speed_10m": [speed] * len(times), "wind_direction_10m": [wind_from] * len(times)}}, {}

            def get(self, source, url):
                raise OSError("station offline")
        return Fake()

    def test_payload_is_complete_and_missing_station_is_reported(self):
        out = D.snapshot(".", self.OPS, NOW, self.client())
        self.assertEqual((out["status"], out["direction"], out["change"]["to"], out["change"]["alert"]), ("available", "25", "07", True))
        self.assertIn("offline", out["sources"]["station_wind"]["error"])
        hours = out["change"]["hours"]
        self.assertTrue(all(h["measured"] is None for h in hours))
        self.assertTrue(all(h["forecast"] is None for h in hours if h["from"] < "2026-12-22T08"))
        now = next(h for h in hours if h["from"].startswith("2026-12-22T08"))["forecast"]
        self.assertTrue(now["low_kt"] <= now["tailwind_kt"] + 1 and now["high_kt"] >= now["tailwind_kt"] - 1 and now["tailwind_kt"] > 5)
        json.dumps(out, allow_nan=False)

    def test_a_missing_file_of_the_current_day_is_an_error(self):
        with patch("fra_forecast.sources.dwd_observations", return_value=[]), self.assertRaises(ValueError):
            D.fetch_station(None, NOW)

    def test_failures_are_named_and_not_hammered(self):
        client = self.client(fail=True)
        for later in (0, 5, 30):
            out = D.snapshot(".", self.OPS, NOW + later, client)
        self.assertEqual((out["status"], out["reason"], out["change"], type(client).calls), ("unavailable", "Wind forecast not available", None, 1))

    def test_ensemble_is_counted_but_does_not_move_the_probability(self):
        without = D.snapshot(".", self.OPS, NOW, self.client())
        self.assertIsNone(without["change"]["ensemble"])
        self.assertIn("offline", without["sources"]["ensemble"]["error"])
        self.setUp()
        runs = [(8, 70)] * 13 + [(8, 250)] * 7
        out = D.snapshot(".", self.OPS, NOW, self.client(ensemble=runs))
        self.assertEqual(out["change"]["ensemble"], {"runs": 20, "to_change": 13})
        self.assertEqual(out["change"]["probability"], without["change"]["probability"])
        hour = next(h for h in out["change"]["hours"] if h["forecast"])["forecast"]["ensemble_kt"]
        self.assertEqual((len(hour), sum(v > 0 for v in hour)), (20, 13))

    def test_unknown_direction_and_foreign_grid_point_give_no_forecast(self):
        self.assertEqual(D.snapshot(".", {"reported": None, "observed": {"direction": None}}, NOW, self.client())["reason"], "Operating direction not known")
        self.setUp()
        self.assertEqual(D.snapshot(".", self.OPS, NOW, self.client(lat=50.1))["status"], "unavailable")

    def test_measured_hours_need_enough_readings_and_carry_the_sign_of_the_direction(self):
        base = NOW // 3600 * 3600
        station = [(base - 3600 + 600 * k, 10.0, 70.0) for k in range(1, 7)] + [(base - 7200 + 600 * k, 10.0, 70.0) for k in range(1, 3)]
        for direction, sign in (("25", 1), ("07", -1)):
            hours = {h["from"]: h["measured"] for h in D.build(steady(5, 70), station, direction, NOW)["hours"]}
            self.assertAlmostEqual(hours[D.iso(base - 3600)]["tailwind_kt"], sign * 10)
            self.assertIsNone(hours[D.iso(base - 7200)])

    def test_tipping_point_is_higher_for_25(self):
        self.assertGreater(D.tipping_point(D.load(), "25"), D.tipping_point(D.load(), "07") + 1)


if __name__ == "__main__":
    unittest.main()
