import unittest

from fra_forecast import snow_ml, snow_mos, snow_mos_r3 as r3

PP = snow_ml.load_artifact()


def block(start, p=0.6, t=-1.0, day=0):
    return {s: {day: {"t": t, "td": t - 1, "p": p, "snow": 0.4}} for s in snow_mos.block_stamps(start)}


class History(unittest.TestCase):
    def test_parse_hist_is_newest_run(self):
        data = {"hourly": {"time": ["2023-01-10T00:00", "2023-01-10T01:00"], "temperature_2m": [-1.0, None],
                           "precipitation": [0.2, 0.0]}}
        out = r3.parse_hist(data, ("temperature_2m", "precipitation"), {})
        self.assertEqual(out["2023011000"], {0: {"t": -1.0, "p": 0.2}})
        self.assertEqual(out["2023011001"], {0: {"p": 0.0}})   # a missing value stays missing

    def test_history_ends_where_previous_runs_start(self):
        self.assertLess(r3.HIST_END, snow_mos.START)
        url = r3.hist_url(50.0, 8.5, r3.HIST_START, r3.HIST_END, "icon_seamless", ("temperature_2m",))
        self.assertIn("historical-forecast-api", url)
        self.assertNotIn("previous_day", url)

    def test_consistency(self):
        a = {"2024020101": {0: {"t": 1.0, "p": 0.5}}, "2024020102": {0: {"t": 2.0, "p": 0.0}}}
        b = {"2024020101": {0: {"t": 1.5, "p": 0.3}}, "2024020102": {0: {"t": 2.0, "p": 0.2}}}
        c = r3.consistency(a, b)
        self.assertEqual(c["hours"], 2)
        self.assertEqual(c["t_mean_abs_diff_c"], 0.25)
        self.assertEqual(c["wet_hour_agreement"], 0.5)


@unittest.skipIf(PP is None, "snow-pp-v1 artifact missing")
class Timing(unittest.TestCase):
    def test_timing_uses_the_block_before_never_after(self):
        """The next block's hours come from newer runs at the newest lead: changing them must change nothing."""
        icon = {**block("2025011000", p=0.0), **block("2025011006"), **block("2025011012", p=0.0)}
        x = r3.timing_features(PP, icon, "2025011006", 0)
        self.assertEqual(len(x), len(r3.TIMING_FEATURES))
        icon.update(block("2025011012", p=3.0, t=-5.0))
        self.assertEqual(r3.timing_features(PP, icon, "2025011006", 0), x)
        icon.update(block("2025011000", p=2.0))
        self.assertNotEqual(r3.timing_features(PP, icon, "2025011006", 0), x)

    def test_precipitation_spread(self):
        icon = block("2025011006", p=0.0)
        stamps = snow_mos.block_stamps("2025011006")
        icon[stamps[0]][0]["p"] = 1.0   # all precipitation in the first hour
        x = r3.timing_features(PP, icon, "2025011006", 0)
        self.assertEqual(x[:4], [1.0, 1.0, 0.0, 1.0])
        self.assertEqual(x[-1], 0.0)    # no block before it in the data: flagged, not filled

    def test_dry_block(self):
        x = r3.timing_features(PP, block("2025011006", p=0.0), "2025011006", 1)
        self.assertEqual(x, [0.0] * len(r3.TIMING_FEATURES))   # day 1 values absent


class FalseAlarms(unittest.TestCase):
    def items(self):
        starts = ["2025011000", "2025011006", "2025011012", "2025011018", "2025011500", "2025011506"]
        ys = [0, 1, 0, 0, 0, 0]
        return [{"start": s, "day": 1, "y": y} for s, y in zip(starts, ys)]

    def test_alarm_counts(self):
        preds = [0.5, 0.6, 0.5, 0.1, 0.4, 0.0]
        r = r3.alarm_counts(self.items(), preds, 0.3, 1)
        self.assertEqual((r["alarms"], r["false_alarms"], r["pod"]), (4, 3, 1.0))
        self.assertEqual(r["false_alarms_near_snow"], 2)          # 00 and 12 sit next to the snow at 06
        self.assertEqual(r["days"], {"alarm_days": 2, "false_alarm_days": 1, "far": 0.5, "pod": 1.0})

    def test_matched_threshold_keeps_detection(self):
        preds = [0.5, 0.6, 0.5, 0.1, 0.4, 0.0]
        t = r3.matched_threshold(self.items(), preds, 1, 1.0)
        self.assertEqual(t, 0.6)
        self.assertEqual(r3.alarm_counts(self.items(), preds, t, 1)["false_alarms"], 0)

    def test_matched_threshold_accepts_a_rounded_target(self):
        # 49 of 99 events is 0.49495, reported as 0.495: the threshold that gives it must still count.
        items = [{"day": 1, "start": str(i), "y": int(i < 99)} for i in range(120)]
        preds = [0.5 if i < 49 else 0.1 for i in range(99)] + [0.05] * 21
        self.assertEqual(r3.matched_threshold(items, preds, 1, 0.495), 0.5)


class BootstrapCheckTest(unittest.TestCase):
    def test_identical_variant_shows_no_difference(self):
        from fra_forecast import snow_mos_r3_check as check
        rows = [{"start": f"202501{1 + i // 4:02d}{(i % 4) * 6:02d}", "day": 1, "winter": 2025,
                 "observed": int(i % 5 == 0), "v3": 0.6 if i % 5 == 0 or i % 7 == 0 else 0.1} for i in range(80)]
        for r in rows:
            r["same"] = r["v3"]
        out = check.check(rows, reps=50, variants=("same",))["1"]["variants"]["same"]
        self.assertEqual(out["false_alarms_ci"], [0, 0])
        self.assertEqual(out["observed"]["brier"], 0)


if __name__ == "__main__":
    unittest.main()
