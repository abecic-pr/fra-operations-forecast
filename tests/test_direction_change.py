from datetime import datetime, timezone
import json
import math
import unittest
from unittest.mock import patch

from fra_forecast import direction_change as D, direction_outlook as O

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


def ecmwf(speed_kt, wind_from, published=NOW - 1800):
    """A run with steady wind, 3-hourly over 6 days, in m/s components."""
    start = published // 10800 * 10800 - 6 * 3600
    angle, ms = math.radians(wind_from), speed_kt / O.KT
    n = 49
    return {"run": D.iso(start), "published": D.iso(published), "times": [D.iso(start + 10800 * k) for k in range(n)], "u": [-ms * math.sin(angle)] * n, "v": [-ms * math.cos(angle)] * n}


def ensemble(speed_kt, wind_from, apart_kt, published=NOW - 1800):
    """51 steady runs, their tailwinds spread evenly; `apart_kt(day)` is half the distance between the outermost."""
    run, day = ecmwf(speed_kt, wind_from, published), lambda t: max(0, (t - published) // 86400)
    middle = O.hourly(run)
    return {"run": run["run"], "published": run["published"], "hours": O.spread([{t: w + apart_kt(day(t)) * k / 25 for t, w in middle.items()} for k in range(-25, 26)])}


class Outlook(unittest.TestCase):
    def test_runs_that_lie_apart_widen_the_range_and_soften_the_chance(self):
        run, width = ecmwf(4, 70), lambda h: h["range_80_kt"][1] - h["range_80_kt"][0]
        close, wide = (O.build(run, "25", NOW, ensemble(4, 70, lambda d, k=k: k)) for k in (1, 10))
        self.assertEqual((close["model"], close["ensemble_run"]), ("direction-outlook-v2.1", run["run"]))
        for a, b in zip(close["hours"], wide["hours"]):
            self.assertGreater(width(b), width(a) + 2)
            if a["operating"]:
                self.assertTrue(.5 < b["chance_07"] < a["chance_07"])
        later = O.build(run, "25", NOW, ensemble(4, 70, lambda d: 1 + 3 * d))["hours"]
        self.assertGreater(width(later[-1]), width(later[0]) + 2)

    def test_the_run_before_is_compared_and_only_an_unusual_shift_is_named(self):
        new, calm = ecmwf(4, 70), lambda d: 1
        earlier = {**ecmwf(4, 250, NOW - 1800), "run": D.iso(D._unix(new["run"]) - O.RUN_EVERY_S)}
        out = lambda: O.build(new, "25", NOW, ensemble(4, 70, calm))
        west = O.compare(out(), {"run": earlier["run"], "single": earlier, "ensemble": ensemble(4, 250, calm)}, "25", NOW)
        shift = west["previous"]["shift"]
        self.assertTrue(shift["chance_07"] > .5 > shift["previous_chance_07"] and west["previous"]["run"] == earlier["run"])
        self.assertTrue(all((h["previous_chance_07"] is None) == (h["chance_07"] is None) for h in west["hours"]))
        same = O.compare(out(), {"run": earlier["run"], "single": {**new, "run": earlier["run"]}, "ensemble": ensemble(4, 70, calm)}, "25", NOW)
        self.assertEqual((same["previous"]["run"], same["previous"]["shift"]), (earlier["run"], None))
        self.assertIsNone(O.compare(out(), {"run": new["run"], "single": new, "ensemble": ensemble(4, 70, calm)}, "25", NOW)["previous"])  # not the run right before
        self.assertIsNone(O.compare(O.build(new, "25", NOW), {"run": earlier["run"], "single": earlier, "ensemble": ensemble(4, 250, calm)}, "25", NOW)["previous"])

    def test_the_ensemble_of_the_run_before_is_the_newest_of_its_day(self):
        for hour, single, runs in ((0, "2026-12-29T18", "2026/12/29/0600Z/"), (6, "2026-12-30T00", "2026/12/30/0000Z/"), (12, "2026-12-30T06", "2026/12/30/0600Z/"), (18, "2026-12-30T12", "2026/12/30/0600Z/")):
            with patch.object(O, "read_run") as read, patch.object(O, "read_ensemble") as apart:
                self.assertTrue(O.fetch_previous({"run": f"2026-12-30T{hour:02}:00:00Z"})["run"].startswith(single))
                self.assertTrue(read.call_args[0][0].endswith(f"{single[8:10]}/{single[11:13]}00Z/") and apart.call_args[0][0].endswith(runs))

    def test_an_ensemble_with_gaps_leaves_the_whole_chart_to_the_earlier_model(self):
        run, short = ecmwf(4, 70), ensemble(4, 70, lambda d: 1)
        short["hours"] = {t: v for t, v in short["hours"].items() if t < NOW + 48 * 3600}
        out = O.build(run, "25", NOW, short)
        self.assertEqual((out["model"], out["ensemble_run"], out["hours"]), ("direction-outlook-v1", None, O.build(run, "25", NOW)["hours"]))

    def test_wind_components_give_the_tailwind_on_25(self):
        for wind_from, kt in ((70, 10), (250, -10), (160, 0)):
            self.assertTrue(all(abs(v - kt) < 1e-6 for v in O.hourly(ecmwf(10, wind_from)).values()))

    def test_covers_four_days_from_the_current_hour_and_leaves_the_night_empty(self):
        hours = O.build(ecmwf(8, 70), "25", NOW)["hours"]
        starts = [D._unix(h["from"]) for h in hours]
        self.assertEqual(starts, [starts[0] + 3600 * k for k in range(len(starts))])
        self.assertTrue(starts[0] <= NOW < starts[0] + 3600 and starts[-1] < NOW - 1800 + 96 * 3600 and len(hours) >= 95)
        self.assertTrue(all((h["chance_07"] is None) != h["operating"] for h in hours))
        self.assertEqual({h["lead_day"] for h in hours}, {1, 2, 3, 4})

    def test_wind_decides_and_the_range_grows_with_lead_time(self):
        east, west = (O.build(ecmwf(10, d), "25", NOW)["hours"] for d in (70, 250))
        self.assertTrue(all(h["chance_07"] > .9 for h in east[30:] if h["operating"]) and all(h["chance_07"] < .1 for h in west if h["operating"]))
        for h in east:
            self.assertTrue(h["range_80_kt"][0] < h["range_50_kt"][0] < h["tailwind_25_kt"] < h["range_50_kt"][1] < h["range_80_kt"][1])
        width = [h["range_80_kt"][1] - h["range_80_kt"][0] for h in east]
        self.assertGreater(width[-1], width[0] + .5)

    def test_direction_in_use_counts_less_with_every_day(self):
        a, b = (O.build(ecmwf(1, 70), d, NOW)["hours"] for d in ("07", "25"))
        gap = [x["chance_07"] - y["chance_07"] for x, y in zip(a, b) if x["operating"]]
        self.assertGreater(gap[0], .1)
        self.assertLess(gap[-1], .05)

    def test_same_run_is_not_read_twice_and_an_unreadable_one_is_an_error(self):
        known = ecmwf(5, 70)
        with patch.object(O, "_json", return_value={"reference_time": known["run"]}), patch.object(O, "read_run") as read:
            self.assertIs(O.fetch(known), known)
            read.assert_not_called()
            read.side_effect = RuntimeError("Decoder error")
            with self.assertRaises(ValueError):
                O.fetch(None)

    def test_earlier_run_is_the_newest_published_by_then(self):
        then, asked = NOW // 3600 * 3600 - D.PAST_H * 3600, []  # 02:00
        published = {"2026/12/22/0000Z": "2026-12-22T02:30:00Z", "2026/12/21/2100Z": "2026-12-21T22:12:00Z"}

        def meta(path):
            asked.append(path)
            return {"created_at": next(at for name, at in published.items() if name in path)}
        with patch.object(O, "_json", side_effect=meta), patch.object(D, "read_archived", return_value=steady(5, 70)) as read:
            found = D.fetch_earlier(NOW)
            self.assertEqual((found["run"], found["published"]), ("2026-12-21T21:00:00Z", "2026-12-21T22:12:00Z"))
            self.assertIn("2026/12/21/2100Z", read.call_args.args[0])
            asked.clear()
            self.assertIs(D.fetch_earlier(NOW, found), found)
            self.assertEqual((len(asked), read.call_count), (1, 1))
            read.side_effect = RuntimeError("Decoder error")
            with self.assertRaises(ValueError):
                D.fetch_earlier(NOW)


class Snapshot(unittest.TestCase):
    OPS = {"reported": {"operating_direction": "25", "since": "2026-12-21T05:00:00Z"}, "observed": {"direction": "25"}}

    def setUp(self):
        for store, key, empty in ((D._wind, "series", None), (D._ensemble, "members", None), (D._station, "rows", []), (D._outlook, "run", None), (D._spread, "run", None), (D._before, "run", None), (D._earlier, "run", None)):
            store.update({"at": None, "tried": None, "error": None, key: empty})
        offline = patch("fra_forecast.direction_outlook.fetch", side_effect=OSError("outlook offline"))
        self.outlook = offline.start()
        self.addCleanup(offline.stop)
        apart = patch("fra_forecast.direction_outlook.fetch_ensemble", side_effect=OSError("ensemble offline"))
        self.apart = apart.start()
        self.addCleanup(apart.stop)
        before = patch("fra_forecast.direction_outlook.fetch_previous", side_effect=OSError("archive offline"))
        before.start()
        self.addCleanup(before.stop)
        earlier = patch("fra_forecast.direction_change.fetch_earlier", side_effect=OSError("archive offline"))
        earlier.start()
        self.addCleanup(earlier.stop)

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

    def test_outlook_stands_alone_and_does_not_move_the_warning(self):
        without = D.snapshot(".", self.OPS, NOW, self.client())
        self.assertIsNone(without["outlook"])
        self.assertIn("offline", without["sources"]["outlook"]["error"])
        self.setUp()
        self.outlook.side_effect, self.outlook.return_value = None, ecmwf(10, 250)
        self.assertEqual(D.snapshot(".", self.OPS, NOW, self.client())["change"], without["change"])
        self.setUp()
        self.outlook.side_effect, self.outlook.return_value = None, ecmwf(10, 250)
        out = D.snapshot(".", self.OPS, NOW, self.client(fail=True))
        self.assertEqual((out["status"], out["change"]), ("unavailable", None))
        self.assertTrue(out["outlook"]["hours"])
        self.assertIsNone(out["outlook"]["ensemble_run"])
        self.assertIn("offline", out["sources"]["outlook_ensemble"]["error"])
        self.setUp()
        self.outlook.side_effect, self.outlook.return_value = None, ecmwf(10, 250)
        self.apart.side_effect, self.apart.return_value = None, ensemble(10, 250, lambda d: 2)
        fuller = D.snapshot(".", self.OPS, NOW, self.client())
        self.assertEqual((fuller["change"], fuller["outlook"]["ensemble_run"]), (without["change"], out["outlook"]["run"]))
        self.assertIsNone(D.snapshot(".", self.OPS, NOW + 15 * 3600, self.client(fail=True))["outlook"])  # the run is too old by then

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

    def test_past_hours_carry_the_forecast_of_that_time_only(self):
        base = NOW // 3600 * 3600
        then = base - D.PAST_H * 3600
        run = {"run": D.iso(then - 3 * 3600), "published": D.iso(then - 1800), "series": steady(5, 70, then - 3 * 3600)}
        early = [(then - 600 * k, 5.0, 70.0) for k in range(2, 8)]
        late = [(then + 600 * k, 20.0, 250.0) for k in range(37)]
        out = D.build(steady(5, 250), early + late, "25", NOW, earlier=run)
        old = [h["earlier"] for h in out["hours"]]
        self.assertTrue(all(old[:D.PAST_H]) and not any(old[D.PAST_H:]))
        self.assertTrue(all(h["forecast"] is None for h in out["hours"][:D.PAST_H]))
        self.assertEqual(old, [h["earlier"] for h in D.build(steady(5, 250), early, "25", NOW, earlier=run)["hours"]])  # later readings leave it as it was
        self.assertGreater(old[0]["tailwind_kt"], 0)
        self.assertEqual((out["earlier"]["hours"], out["earlier"]["inside"]), (D.PAST_H, 0))
        self.assertGreater(out["earlier"]["off_kt"], 20)
        self.assertIsNone(D.build(steady(5, 250), early, "25", NOW, earlier={**run, "published": D.iso(then + 60)})["earlier"])

    def test_tipping_point_is_higher_for_25(self):
        self.assertGreater(D.tipping_point(D.load(), "25"), D.tipping_point(D.load(), "07") + 1)


if __name__ == "__main__":
    unittest.main()
