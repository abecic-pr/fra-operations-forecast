import random
import unittest
from datetime import datetime

from fra_forecast import snow_ml, snow_mos
from fra_forecast.domain import UTC

PP = snow_ml.load_artifact()


def response(times, **series):
    return {"hourly": {"time": times, **series}}


@unittest.skipIf(PP is None, "snow-pp-v1 artifact missing")
class SnowMos(unittest.TestCase):
    def test_parse_previous_runs_keeps_days_apart_and_skips_nulls(self):
        times = ["2025-01-10T00:00", "2025-01-10T01:00"]
        data = response(times, temperature_2m=[-1.0, -1.2], temperature_2m_previous_day1=[None, -0.4],
                        dew_point_2m=[-2.0, -2.1], dew_point_2m_previous_day1=[None, -1.0])
        out = snow_mos.parse_block(data, ("temperature_2m", "dew_point_2m"), {})
        self.assertEqual(out["2025011000"], {0: {"t": -1.0, "td": -2.0}})
        self.assertEqual(out["2025011001"][1], {"t": -0.4, "td": -1.0})
        self.assertEqual(snow_mos.var_name("snowfall", 2), "snowfall_previous_day2")

    def test_month_chunks_cover_the_range(self):
        from datetime import date
        chunks = list(snow_mos.months(date(2024, 2, 1), date(2024, 4, 10)))
        self.assertEqual(chunks[0], (date(2024, 2, 1), date(2024, 2, 29)))
        self.assertEqual(chunks[-1], (date(2024, 4, 1), date(2024, 4, 10)))

    def test_dataset_uses_only_labelled_cold_season_hours(self):
        forecasts = {"2025011006": {0: {"t": -1.0, "td": -2.0, "p": 0.5, "snow": 0.4}, 1: {"t": 1.0, "td": 0.0, "p": 0.2}},
                     "2025071006": {0: {"t": 20.0, "td": 12.0, "p": 1.0}},
                     "2025011007": {0: {"t": -1.0, "td": -2.0, "p": 0.5}}}
        hours = {"2025011006": {"wrtr": 7, "rs_ind": 1, "r1": 0.4}, "2025071006": {"wrtr": 6, "rs_ind": 1, "r1": 1.0},
                 "2025011007": {}}  # unlabelled hour
        rows = snow_mos.dataset(forecasts, hours, PP)
        self.assertEqual(sorted((r["stamp"], r["day"]) for r in rows), [("2025011006", 0), ("2025011006", 1)])
        self.assertEqual(len(rows[0]["x"]), len(snow_mos.FEATURES))

    def test_fit_and_predict_learn_cold_wet_hours(self):
        rng = random.Random(1)
        rows, ys = [], []
        for _ in range(600):
            t = rng.uniform(-4, 8); p = rng.choice([0.0, 0.0, 0.3, 1.0])
            row = {"t": t, "td": t - 1, "p": p, "snow": 0.5 if t < 1 and p else 0.0}
            rows.append(snow_mos.features(PP, row, p, 1.0)); ys.append(int(t < 1 and p > 0))
        model = snow_ml._fit_logistic(rows, ys, 1.0)
        art = {"model": model}
        cold = snow_mos.predict(art, PP, {"t": -1.5, "td": -2.5, "p": 0.8, "snow": 0.6}, 0.8, 24)
        warm = snow_mos.predict(art, PP, {"t": 6.0, "td": 4.0, "p": 0.8, "snow": 0.0}, 0.8, 24)
        dry = snow_mos.predict(art, PP, {"t": -1.5, "td": -2.5, "p": 0.0, "snow": 0.0}, 0.0, 24)
        self.assertGreater(cold, 0.7)
        self.assertLess(warm, 0.1)
        self.assertLess(dry, 0.2)
        self.assertIsNone(snow_mos.predict(art, PP, {"t": None, "td": 0, "p": 0}, 0, 1))

    def test_missing_artifact_gives_none(self):
        self.assertIsNone(snow_mos.predict(None, PP, {"t": 0.0, "td": -1.0, "p": 0.5}, 0.5, 1))

if __name__ == "__main__":
    unittest.main()
