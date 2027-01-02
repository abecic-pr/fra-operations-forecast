import unittest
from datetime import datetime, timedelta

from fra_forecast import snow_ml, snow_mos, snow_mos_v3 as v3
from fra_forecast import snow_mos_exp as exp
from fra_forecast.domain import UTC, iso

PP = snow_ml.load_artifact()
NOW = datetime(2026, 12, 12, 5, tzinfo=UTC)


def winter_rows(start, n=12, t=-1.0, p=0.6, code=73):
    return [{"valid_time": iso(start + timedelta(hours=k)), "temperature_c": t, "dew_point_c": t - 1, "precipitation_mm": p,
             "snowfall_cm": 0.4 if t < 1 and p else 0.0, "weather_code": code, "cloud_cover_pct": 90.0} for k in range(n)]


def other(start, n=12, t=-2.0, p=0.5, snow=0.3):
    return {iso(start + timedelta(hours=k)): {"t": t, "p": p, "snow": snow} for k in range(n)}


@unittest.skipIf(PP is None, "snow-pp-v1 artifact missing")
class SnowMosV3(unittest.TestCase):
    def test_live_vector_matches_training_vector(self):
        """The same forecast hours give the same features in training (exp.dataset) and live (live_features)."""
        start = datetime(2025, 1, 10, 0, tzinfo=UTC)
        stamps = snow_mos.block_stamps("2025011000")
        icon = {s: {0: {"t": -1.0, "td": -2.0, "p": 0.6, "snow": 0.4, "wc": 73, "cc": 90.0}} for s in stamps}
        others = {"gfs": {s: {0: {"t": -2.0, "p": 0.5, "snow": 0.3}} for s in stamps},
                  "ecmwf": {s: {0: {"t": -2.0, "p": 0.5, "snow": 0.3}} for s in stamps}}
        hours = {s: {"wrtr": 7, "rs_ind": 1, "r1": 0.3} for s in stamps}
        row = exp.dataset("01420", icon, others, hours, PP)[0]
        live_rows = winter_rows(start + timedelta(hours=1), n=6)
        live_others = {"gfs": other(start + timedelta(hours=1), 6), "ecmwf": other(start + timedelta(hours=1), 6)}
        x_live = v3.live_features(PP, live_rows, live_others, 3)
        self.assertEqual(len(x_live), len(v3.FEATURES))
        for a, b in zip(v3.vector(row["x"]), x_live):
            self.assertAlmostEqual(a, b, places=6)

    def test_ecmwf_only_for_short_leads(self):
        start = NOW + timedelta(hours=1)
        rows, others = winter_rows(start, 40), {"gfs": other(start, 40), "ecmwf": other(start, 40)}
        flag = v3.FEATURES.index("ecmwf_available")
        self.assertEqual(v3.live_features(PP, rows[:6], others, 1 + 3)[flag], 1.0)
        self.assertEqual(v3.live_features(PP, rows[20:26], others, 21 + 3)[flag], 0.0)
        self.assertEqual(v3.live_features(PP, rows[20:26], others, 21 + 3)[v3.FEATURES.index("gfs_available")], 1.0)

    def test_missing_models_become_flags_not_values(self):
        x = v3.live_features(PP, winter_rows(NOW, 6), None, 4)
        for name in ("gfs_available", "ecmwf_available", "gfs_t_min"):
            self.assertEqual(x[v3.FEATURES.index(name)], 0.0)

    def test_predict_windows_and_end_of_horizon(self):
        art = {"model": {"intercept": 0.0, "coef": [0.0] * len(v3.FEATURES), "mean": [0.0] * len(v3.FEATURES),
                         "scale": [1.0] * len(v3.FEATURES)}}
        rows = winter_rows(NOW + timedelta(hours=1), 8)
        out = v3.predict_windows(rows, NOW, art, PP, {"gfs": other(NOW, 12)})
        self.assertEqual(out[0], 0.5)
        self.assertIsNone(out[-1])             # fewer than 5 hours left
        self.assertEqual(v3.predict_windows(rows, NOW, None, PP), [None] * 8)

    def test_parse_other_models(self):
        data = {"hourly": {"time": ["2026-12-12T06:00", "2026-12-12T07:00"],
                           "temperature_2m_gfs_seamless": [-1.0, -1.5], "precipitation_gfs_seamless": [0.2, 0.0],
                           "snowfall_gfs_seamless": [0.1, 0.0], "temperature_2m_ecmwf_ifs025": [-0.5, None],
                           "precipitation_ecmwf_ifs025": [0.1, 0.1], "snowfall_ecmwf_ifs025": [0.0, 0.0]},
                "hourly_units": {"temperature_2m_gfs_seamless": "°C", "precipitation_gfs_seamless": "mm", "snowfall_gfs_seamless": "cm"}}
        out = v3.parse_other_models(data)
        self.assertEqual(out["gfs"]["2026-12-12T06:00:00Z"], {"t": -1.0, "p": 0.2, "snow": 0.1})
        self.assertEqual(list(out["ecmwf"]), ["2026-12-12T06:00:00Z"])   # the hour with a gap is left out
        data["hourly_units"]["snowfall_gfs_seamless"] = "inch"
        with self.assertRaises(ValueError):
            v3.parse_other_models(data)


class ExperimentRound2(unittest.TestCase):
    def test_persistence_uses_the_hour_before_the_block_and_newest_run_only(self):
        hours = {"2025011000": {"wrtr": 7, "rs_ind": 1, "r1": 0.2}, "2025011001": {"wrtr": 0, "rs_ind": 0, "r1": 0.0}}
        self.assertEqual(exp.obs_features(hours, "2025011000", 0), [1.0, 1.0])
        self.assertEqual(exp.obs_features(hours, "2025011000", 1), [0.0, 0.0])
        self.assertEqual(exp.obs_features({}, "2025011000", 0), [0.0, 0.0])

    def test_ecmwf_is_dropped_beyond_the_newest_run(self):
        self.assertEqual(exp.ECMWF_DAYS, (0,))
        self.assertEqual(exp.upper_features([{"t850": -3.0}] * 6), [-3.0, 1.0])
        self.assertEqual(exp.upper_features([{}] * 6), [0.0, 0.0])
        self.assertEqual(len(exp.feature_names(exp.V3 + ("upper", "obs"))),
                         len(snow_mos.FEATURES) + len(exp.ICON_FEATURES) + len(exp.MODEL_FEATURES) + 4)


if __name__ == "__main__":
    unittest.main()
