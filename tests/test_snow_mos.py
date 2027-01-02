import random
import unittest
from datetime import date, datetime

from fra_forecast import snow_ml, snow_mos
from fra_forecast.domain import UTC

PP = snow_ml.load_artifact()


@unittest.skipIf(PP is None, "snow-pp-v1 artifact missing")
class SnowMos(unittest.TestCase):
    def test_parse_previous_runs_keeps_days_apart_and_skips_nulls(self):
        data = {"hourly": {"time": ["2025-01-10T00:00", "2025-01-10T01:00"], "temperature_2m": [-1.0, -1.2],
                           "temperature_2m_previous_day1": [None, -0.4]}}
        out = snow_mos.parse_block(data, ("temperature_2m",), {})
        self.assertEqual(out["2025011000"], {0: {"t": -1.0}})
        self.assertEqual(out["2025011001"][1], {"t": -0.4})

    def test_month_chunks(self):
        chunks = list(snow_mos.months(date(2024, 2, 1), date(2024, 4, 10)))
        self.assertEqual(chunks[0], (date(2024, 2, 1), date(2024, 2, 29)))
        self.assertEqual(chunks[-1], (date(2024, 4, 1), date(2024, 4, 10)))

    def test_blocks_cover_hours_ending_inside_them(self):
        self.assertEqual(snow_mos.block_start("2025011001"), "2025011000")
        self.assertEqual(snow_mos.block_start("2025011006"), "2025011000")
        self.assertEqual(snow_mos.block_start("2025011007"), "2025011006")
        self.assertEqual(snow_mos.block_start("2025011100"), "2025011018")
        self.assertEqual(snow_mos.block_stamps("2025011018")[-1], "2025011100")

    def test_block_label_needs_enough_dry_reports(self):
        start = "2025011000"
        stamps = snow_mos.block_stamps(start)
        snow = {stamps[3]: {"wrtr": 7, "rs_ind": 1, "r1": 0.2}}
        self.assertEqual(snow_mos.block_label(snow, start), 1)
        dry = {s: {"wrtr": 0, "rs_ind": 0, "r1": 0.0} for s in stamps[:4]}
        self.assertEqual(snow_mos.block_label(dry, start), 0)
        self.assertIsNone(snow_mos.block_label({s: {"wrtr": 0, "rs_ind": 0, "r1": 0.0} for s in stamps[:2]}, start))

    def test_features_need_five_forecast_hours(self):
        row = {"t": 0.0, "td": -1.0, "p": 0.4, "snow": 0.3}
        self.assertIsNone(snow_mos.block_features(PP, [row] * 4 + [None, None], 24))
        x = snow_mos.block_features(PP, [row] * 6, 24)
        self.assertEqual(len(x), len(snow_mos.FEATURES))

    def test_fit_and_windows_learn_cold_wet_blocks(self):
        rng = random.Random(1)
        X, ys = [], []
        for _ in range(500):
            t = rng.uniform(-4, 8); p = rng.choice([0.0, 0.0, 0.4, 1.0])
            X.append(snow_mos.block_features(PP, [{"t": t, "td": t - 1, "p": p, "snow": 0.5 if t < 1 and p else 0}] * 6, 24))
            ys.append(int(t < 1 and p > 0))
        art = {"model": snow_ml._fit_logistic(X, ys, 1.0)}
        now = datetime(2026, 12, 12, 6, tzinfo=UTC)

        def hours(t, p):
            return [{"valid_time": f"2026-12-12T{7 + k:02d}:00:00Z", "temperature_c": t, "dew_point_c": t - 1,
                     "precipitation_mm": p, "snowfall_cm": 0.5 if t < 1 and p else 0} for k in range(8)]
        cold = snow_mos.predict_windows(hours(-1.5, 0.8), now, art, PP)
        warm = snow_mos.predict_windows(hours(6.0, 0.8), now, art, PP)
        self.assertGreater(cold[0], 0.7)
        self.assertLess(warm[0], 0.1)
        self.assertIsNone(cold[-1])  # fewer than five hours left


if __name__ == "__main__":
    unittest.main()


class ComparatorTests(unittest.TestCase):
    def test_calibrated_uses_other_winters_only(self):
        pairs = [(1.0, 1, 2024), (1.0, 0, 2024), (1.0, 1, 2025), (0.0, 0, 2025), (0.0, 1, 2024)]
        cal = snow_mos.calibrated(pairs)
        self.assertEqual(cal[0], 1.0)        # 2025 'yes' blocks: 1 of 1 had an event
        self.assertEqual(cal[2], 0.5)        # 2024 'yes' blocks: 1 of 2
        self.assertEqual(cal[3], 1.0)        # 2024 'no' blocks: 1 of 1
        self.assertEqual(cal[4], 0.0)        # 2025 'no' blocks: 0 of 1

    def test_comparator_scored_on_its_own_blocks(self):
        items = [{"start": "2025010100", "winter": 2024, "y": 1, "others": {"m": 1.0}},
                 {"start": "2025010106", "winter": 2024, "y": 0, "others": {"m": None}},
                 {"start": "2026010100", "winter": 2025, "y": 0, "others": {"m": 0.0}}]
        out = snow_mos.comparator_scores(items, [0, 1, 2], [0.9, 0.8, 0.1], {1: 0.05})
        self.assertEqual(out["m"]["n"], 2)
        self.assertEqual(out["m"]["mos_same_blocks"]["n"], 2)
        self.assertEqual(out["m"]["yes_no"]["hits"], 1)


class BlockTableTests(unittest.TestCase):
    def test_columns_line_up(self):
        items = [{"start": "2025010100", "day": 0, "winter": 2024, "y": 1,
                  "base": {"rule": 1.0, "icon_snowfall": 0.0, "snow_pp_v1": 0.42}, "others": {"gfs_seamless": 1.0}},
                 {"start": "2025010106", "day": 1, "winter": 2024, "y": 0,
                  "base": {"rule": 0.0, "icon_snowfall": 0.0, "snow_pp_v1": 0.01}, "others": {"gfs_seamless": None}}]
        cols = snow_mos.block_table(items, [0.61234, 0.02])["columns"]
        self.assertEqual(cols["mos"], [0.6123, 0.02])
        self.assertEqual(cols["gfs_seamless"], [1.0, None])
        self.assertEqual({len(v) for v in cols.values()}, {2})
