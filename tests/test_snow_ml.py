import unittest
from datetime import datetime, timedelta

from fra_forecast import snow_ml
from fra_forecast.domain import UTC, iso


def toy_artifact():
    n = len(snow_ml.TYPE_FEATURES)
    # Colder wet-bulb -> more winter type; more forecast precipitation -> more likely precipitation.
    coef = [0.0] * n
    coef[snow_ml.TYPE_FEATURES.index("tw")] = -3.0
    return {"model_version": snow_ml.MODEL_VERSION, "status": "test",
            "type_model": {"mean": [0.0] * n, "scale": [1.0] * n, "coef": coef, "intercept": 1.5},
            "occurrence_model": {"mean": [0.0] * 4, "scale": [1.0] * 4, "coef": [4.0, 0.0, 0.0, 0.0], "intercept": -2.0},
            "temperature_sigma": [{"lead_max": 6, "sigma_c": 0.8}, {"lead_max": 48, "sigma_c": 1.6}]}


class SnowLabels(unittest.TestCase):
    def test_synop_and_automatic_codes(self):
        self.assertEqual(snow_ml.ww_class(71), "winter")       # SYNOP slight snow
        self.assertEqual(snow_ml.ww_class(66), "winter")       # SYNOP freezing rain
        self.assertEqual(snow_ml.ww_class(61), "liquid")
        self.assertEqual(snow_ml.ww_class(10), "none")
        self.assertEqual(snow_ml.ww_class(171), "winter")      # wawa 71 snow
        self.assertEqual(snow_ml.ww_class(164), "winter")      # wawa 64 freezing rain
        self.assertEqual(snow_ml.ww_class(161), "liquid")
        self.assertEqual(snow_ml.ww_class(141), "unknown")     # precipitation, type not given
        self.assertIsNone(snow_ml.ww_class(-1))

    def test_label_combines_present_weather_and_gauge_form(self):
        self.assertEqual(snow_ml.label(ww=None, wrtr=7, rs_ind=1, r1=0.3), (True, True))
        self.assertEqual(snow_ml.label(ww=161, wrtr=6, rs_ind=1, r1=0.5), (True, False))
        self.assertEqual(snow_ml.label(ww=164, wrtr=6, rs_ind=1, r1=0.5), (True, True))   # freezing beats the gauge's "rain"
        self.assertEqual(snow_ml.label(ww=None, wrtr=0, rs_ind=0, r1=0.0), (False, False))
        self.assertEqual(snow_ml.label(ww=None, wrtr=4, rs_ind=1, r1=0.2), (True, None))  # form unknown: no label
        self.assertEqual(snow_ml.label(ww=None, wrtr=None, rs_ind=None, r1=None), (None, None))
        self.assertEqual(snow_ml.label(ww=10, wrtr=None, rs_ind=1, r1=0.4), (True, None))  # gauge wet, type unknown

    def test_winter_season_label(self):
        self.assertEqual(snow_ml.winter_of("2022011506"), 2021)
        self.assertEqual(snow_ml.winter_of("2021111506"), 2021)


class SnowModel(unittest.TestCase):
    def test_probability_is_product_and_rises_when_colder(self):
        art = toy_artifact()
        cold = snow_ml.predict(art, -1.0, -3.0, 1.0, 1.0, 3)
        warm = snow_ml.predict(art, 6.0, 4.0, 1.0, 1.0, 3)
        self.assertGreater(cold["p_winter_precip"], warm["p_winter_precip"])
        self.assertAlmostEqual(cold["p_winter_precip"], cold["p_precip"] * cold["p_winter_if_precip"], places=3)
        dry = snow_ml.predict(art, -1.0, -3.0, 0.0, 0.0, 3)
        self.assertLess(dry["p_precip"], cold["p_precip"])

    def test_temperature_uncertainty_softens_the_type_probability(self):
        art = toy_artifact()
        sharp = snow_ml.p_type(art, -2.0, -4.0, 1.0, 0.0)
        soft = snow_ml.p_type(art, -2.0, -4.0, 1.0, 2.0)
        self.assertLess(soft, sharp)
        self.assertEqual(snow_ml.sigma_for(art, 3), 0.8)
        self.assertEqual(snow_ml.sigma_for(art, 30), 1.6)
        self.assertEqual(snow_ml.sigma_for(art, 90), 1.6)

    def test_missing_inputs_or_artifact_give_none(self):
        now = datetime(2026, 12, 12, 6, tzinfo=UTC)
        rows = [{"valid_time": iso(now + timedelta(hours=1)), "temperature_c": 0.5, "dew_point_c": None, "precipitation_mm": 0.4}]
        self.assertEqual(snow_ml.predict_hours(rows, now, toy_artifact()), [None])
        self.assertIsNone(snow_ml.predict(None, 0.0, -1.0, 0.4, 0.4, 1))

    def test_scores_and_skill(self):
        s = snow_ml.with_skill(snow_ml.scores([(0.9, True), (0.1, False), (0.6, False), (0.2, True)]), 0.25)
        self.assertEqual((s["hits"], s["misses"], s["false_alarms"]), (1, 1, 1))
        self.assertAlmostEqual(s["brier"], (0.01 + 0.01 + 0.36 + 0.64) / 4, places=4)
        self.assertIn("bss", s)

    def test_committed_artifact_loads_and_predicts(self):
        art = snow_ml.load_artifact()
        if art is None:
            self.skipTest("artifact not built")
        p = snow_ml.predict(art, -1.0, -2.5, 0.8, 1.0, 6)
        q = snow_ml.predict(art, 8.0, 5.0, 0.8, 1.0, 6)
        self.assertGreater(p["p_winter_if_precip"], 0.6)
        self.assertLess(q["p_winter_if_precip"], 0.1)


if __name__ == "__main__":
    unittest.main()


class SnowInWinterJson(unittest.TestCase):
    def test_build_attaches_ml_and_keeps_service_probability_null(self):
        from fra_forecast import winter
        now = datetime(2026, 12, 12, 6, tzinfo=UTC)
        rows = [{"valid_time": iso(now.replace(minute=0) + timedelta(hours=i + 1)), "temperature_c": 0.5, "dew_point_c": -1.0,
                 "wet_bulb_c": winter.wet_bulb(0.5, -1.0), "precipitation_mm": 0.6, "snowfall_cm": 0.4} for i in range(48)]
        out = winter.build(now, rows, None)
        self.assertIn("ml", out)
        self.assertIsNone(out["hours"][0]["probability"])
        if out["ml"].get("status") != "unavailable":
            self.assertGreater(out["hours"][0]["ml"]["p_winter_precip"], 0.3)
