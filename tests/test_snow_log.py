import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from fra_forecast import snow_log, snow_obs
from fra_forecast.domain import UTC, iso
from fra_forecast.winter_sources import metar_flags


def metar(time, wx=None):
    return {"time": time, "wx": wx, **metar_flags(wx)}


def result(issued, windows, corrected=None, thresholds=None, correction=None):
    hours = []
    for i, p in enumerate(windows):
        stamp = iso(issued.replace(minute=0, second=0, microsecond=0) + timedelta(hours=i + 1))
        ml = {"p_winter_6h": p}
        if i == 0 and corrected is not None:
            ml["p_winter_6h_corrected"] = corrected
        hours.append({"valid_time": stamp, "lead_time_hours": i + 1, "ml": ml})
    return {"generated_at": iso(issued), "hours": hours,
            "ml": {"window_model": {"model_version": "snow-mos-v3", "best_threshold": thresholds or {"0": .2, "1": .25, "2": .25},
                                    "correction": correction}}}


class ObservationInput(unittest.TestCase):
    def test_hour_before_the_window_and_freezing_fog_is_not_precipitation(self):
        metars = [metar("2026-12-13T11:20:00Z", "FZFG"), metar("2026-12-13T11:50:00Z"), metar("2026-12-13T12:20:00Z", "-SN")]
        obs = snow_obs.observation(metars, "2026-12-13T13:00:00Z")
        self.assertEqual(obs["hour_ending"], "2026-12-13T12:00:00Z")
        self.assertFalse(obs["winter_precipitation"])  # 12:20 belongs to the hour ending 13:00, after the window began
        self.assertTrue(snow_obs.observation(metars, "2026-12-13T14:00:00Z")["winter_precipitation"])
        self.assertIsNone(snow_obs.observation(metars, "2026-12-13T16:00:00Z"))  # no report: no input, not "dry"

    def test_correction_needs_model_and_observation(self):
        self.assertIsNone(snow_obs.correct_first([], datetime.now(UTC), None, {}, None, {"winter_precipitation": True}))
        self.assertIsNone(snow_obs.correct_first([{}] * 6, datetime.now(UTC), {"model": {}}, {}, None, None))


class Protocol(unittest.TestCase):
    def test_one_entry_per_issue_hour_and_append_only(self):
        with tempfile.TemporaryDirectory() as root:
            t = datetime(2026, 12, 13, 5, 10, tzinfo=UTC)
            self.assertTrue(snow_log.remember(root, result(t, [.1, .2])))
            self.assertFalse(snow_log.remember(root, result(t + timedelta(minutes=30), [.9, .9])))
            self.assertTrue(snow_log.remember(root, result(t + timedelta(hours=1), [.3])))
            log = snow_log.read_log(root)
            self.assertEqual([e["windows"][0]["p"] for e in log], [.1, .3])
            self.assertEqual(log[0]["windows"][0]["first_hour"], "2026-12-13T06:00:00Z")


class Labels(unittest.TestCase):
    def test_final_dwd_label_replaces_metar_and_missing_reports_stay_unlabelled(self):
        metars = [metar(f"2026-12-13T{h:02d}:20:00Z", "SN" if h == 9 else None) for h in range(6, 12)]
        by_hour = snow_obs.metar_hours(metars)
        self.assertEqual(snow_log.label("2026-12-13T07:00:00Z", by_hour, {}), (1, "eddf_metar_provisional"))
        dry = {f"20261213{h:02d}": {"ww": 0} for h in range(7, 13)}
        self.assertEqual(snow_log.label("2026-12-13T07:00:00Z", by_hour, dry), (0, "dwd_01420_final"))
        self.assertEqual(snow_log.label("2026-12-14T07:00:00Z", by_hour, {}), (None, None))

    def test_dwd_zip_is_parsed_by_hour_ending(self):
        import io, zipfile
        text = "STATIONS_ID;MESS_DATUM;QN_8;  WW;WW_Text;eor\n 1420;2026121207;    1; 171;Schnee;eor\n 1420;2026121208;    1;  -1;x;eor\n"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("produkt_ww_stunde_01420.txt", text.encode("latin-1"))
        hours = snow_log.parse_dwd_ww(buf.getvalue())
        self.assertEqual(hours["2026121207"], {"ww": 171})
        self.assertIsNone(hours["2026121208"]["ww"])


class Verification(unittest.TestCase):
    def test_today_and_scores_use_order_lead_and_latest_forecast(self):
        with tempfile.TemporaryDirectory() as root:
            # Block 06-12 UTC: forecast 10 h before (order) at .30, and at 06:10 corrected to .60.
            snow_log.remember(root, result(datetime(2026, 12, 12, 20, 5, tzinfo=UTC), [0.0] * 10 + [.30]))
            snow_log.remember(root, result(datetime(2026, 12, 13, 6, 10, tzinfo=UTC), [.10], corrected=.60,
                                           correction={"best_threshold": .3}))
            metars = [metar(f"2026-12-13T{h:02d}:20:00Z", "SN" if h == 8 else None) for h in range(0, 13)]
            with mock.patch.object(snow_log, "dwd_hours", return_value=({}, None)):
                report = snow_log.build(root, datetime(2026, 12, 13, 12, 30, tzinfo=UTC), metars)
            block = report["today_utc"][1]
            self.assertEqual((block["state"], block["observed"], block["label_source"]), ("over", True, "eddf_metar_provisional"))
            self.assertEqual(block["forecasts"]["order"]["p"], .30)
            self.assertEqual(block["forecasts"]["order"]["outcome"], "hit")
            latest = block["forecasts"]["latest"]
            self.assertEqual((latest["p"], latest["p_v3"], latest["corrected"], latest["threshold"]), (.60, .10, True, .3))
            self.assertEqual(report["scores"]["latest"]["hit"], 1)
            self.assertEqual(report["scores"]["latest_without_correction"]["miss"], 1)
            self.assertEqual(report["today_utc"][2]["state"], "running")
            self.assertTrue(Path(root, "winter-snow-verification.json").exists())

    def test_a_forecast_issued_after_the_window_began_is_not_the_order_forecast(self):
        log = [snow_log.entry(result(datetime(2026, 12, 13, 2, 0, tzinfo=UTC), [0.0] * 4 + [.5]))]
        view = snow_log.block_view(log, "2026-12-13T07:00:00Z", datetime(2026, 12, 13, 3, tzinfo=UTC), {}, {})
        self.assertIsNone(view["forecasts"]["order"])  # issued 02:00, only 4 h before the block
        self.assertEqual(view["forecasts"]["latest"]["p"], .5)
        self.assertEqual(view["state"], "ahead")


class LiveCorrection(unittest.TestCase):
    def test_build_corrects_only_the_first_window_with_the_observation(self):
        from fra_forecast import snow_mos_v3, winter
        v3 = snow_mos_v3.load_artifact()
        if v3 is None:
            self.skipTest("snow-mos-v3 artifact missing")
        model = {**v3["model"], "mean": v3["model"]["mean"] + [0, 0], "scale": v3["model"]["scale"] + [1, 1],
                 "coef": v3["model"]["coef"] + [3.0, 0.0]}
        fake = {"model_version": snow_obs.MODEL_VERSION, "model": model, "best_threshold": .3}
        now = datetime(2026, 12, 13, 12, 40, tzinfo=UTC)
        rows = [{"valid_time": iso(now.replace(minute=0) + timedelta(hours=i + 1)), "temperature_c": -1.0, "dew_point_c": -2.0,
                 "precipitation_mm": 0.3, "snowfall_cm": 0.2, "snow_depth_m": 0.0, "weather_code": 71, "cloud_cover_pct": 100}
                for i in range(48)]
        for r in rows:
            r["wet_bulb_c"] = winter.wet_bulb(r["temperature_c"], r["dew_point_c"])
        observed = {"metar_last_24h": [metar("2026-12-13T11:20:00Z", "SN"), metar("2026-12-13T11:50:00Z", "SN")]}
        with mock.patch.object(snow_obs, "load_artifact", return_value=fake):
            out = winter.build(now, rows, None, observed=observed)
        first = out["hours"][0]["ml"]
        correction = out["ml"]["window_model"]["correction"]
        self.assertEqual(correction["status"], "applied")
        self.assertEqual(correction["observation"]["hour_ending"], "2026-12-13T12:00:00Z")
        self.assertGreater(first["p_winter_6h_corrected"], first["p_winter_6h"])
        self.assertNotIn("p_winter_6h_corrected", out["hours"][1]["ml"])
        with mock.patch.object(snow_obs, "load_artifact", return_value=None):
            out = winter.build(now, rows, None, observed=observed)
        self.assertEqual(out["ml"]["window_model"]["correction"]["status"], "no_model_artifact")
        self.assertNotIn("p_winter_6h_corrected", out["hours"][0]["ml"])


if __name__ == "__main__":
    unittest.main()
