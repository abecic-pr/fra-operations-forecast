import unittest

from fra_forecast import snow_mos_exp as exp


class FeatureTests(unittest.TestCase):
    def test_icon_features_with_and_without_fields(self):
        rows = [{"wc": 73, "fl": 400.0, "cc": 100.0, "ts": -1.0}] * 3 + [{"wc": 61, "fl": 900.0, "cc": 50.0, "ts": 0.5}] * 3
        x = exp.icon_features(rows)
        self.assertEqual(len(x), len(exp.ICON_FEATURES))
        self.assertAlmostEqual(x[0], 0.5)      # snow codes
        self.assertAlmostEqual(x[2], 0.5)      # liquid codes
        self.assertEqual(x[3], 1.0)
        self.assertAlmostEqual(x[4], 0.4)      # freezing level min in km
        self.assertEqual(exp.icon_features([{}] * 6), [0.0] * len(exp.ICON_FEATURES))

    def test_model_features_flag_missing_models(self):
        gfs = exp.model_block([{"t": -1.0, "p": 0.5, "snow": 0.3}] * 6)
        x = exp.model_features({"gfs": gfs, "ecmwf": None}, 0.0)
        self.assertEqual(len(x), len(exp.MODEL_FEATURES))
        self.assertEqual(x[:2], [1.0, 1.0])
        self.assertEqual(x[4:8], [0.0] * 4)
        self.assertAlmostEqual(x[-1], 0.5)     # ICON no, GFS yes
        self.assertIsNone(exp.model_block([{"t": 1.0, "p": 0.0, "snow": 0.0}] * 3))
