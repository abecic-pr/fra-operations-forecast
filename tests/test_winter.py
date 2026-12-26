import unittest
from datetime import datetime, timedelta

from fra_forecast.domain import UTC, iso
from fra_forecast import winter


def hour(stamp, **values):
    row = {"valid_time": stamp, "temperature_c": 3.0, "dew_point_c": 1.0, "precipitation_mm": 0.0,
           "snowfall_cm": 0.0, "snow_depth_m": 0.0, "weather_code": 3}
    row.update(values)
    row["wet_bulb_c"] = winter.wet_bulb(row["temperature_c"], row["dew_point_c"])
    return row


class WinterRules(unittest.TestCase):
    def test_wet_bulb_is_between_dew_point_and_temperature(self):
        self.assertAlmostEqual(winter.wet_bulb(20, 20), 20, delta=0.3)
        value = winter.wet_bulb(2.0, -2.0)
        self.assertTrue(-2.0 < value < 2.0)

    def test_levels(self):
        self.assertEqual(winter.service_level(hour("t"))[0], "none")
        self.assertEqual(winter.service_level(hour("t", temperature_c=-0.5, dew_point_c=-1.0))[0], "leicht")
        self.assertEqual(winter.service_level(hour("t", temperature_c=-1, dew_point_c=-2, precipitation_mm=0.6, snowfall_cm=0.4))[0], "mittel")
        self.assertEqual(winter.service_level(hour("t", temperature_c=-1, dew_point_c=-2, precipitation_mm=1.5, snowfall_cm=1.2))[0], "schwer")
        self.assertEqual(winter.service_level(hour("t", temperature_c=-1, precipitation_mm=0.3, weather_code=67))[0], "schwer")
        self.assertEqual(winter.service_level({"valid_time": "t"})[0], "unknown")

    def test_order_deadline_is_eight_hours_before_first_moderate_hour(self):
        now = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
        rows = [hour(iso(now + timedelta(hours=i + 1))) for i in range(48)]
        rows[15] = hour(rows[15]["valid_time"], temperature_c=-1, dew_point_c=-2, precipitation_mm=0.8, snowfall_cm=0.5)
        result = winter.build(now, rows, None)
        self.assertEqual(result["order"]["status"], "order_by")
        self.assertEqual(result["order"]["event_start"], "2026-12-11T01:00:00Z")
        self.assertEqual(result["order"]["order_by"], "2026-12-10T17:00:00Z")
        self.assertTrue(all(h["probability"] is None for h in result["hours"]))

    def test_missing_forecast_is_unknown_not_safe(self):
        result = winter.build(datetime(2026, 12, 10, 9, 0, tzinfo=UTC), [], None)
        self.assertEqual({h["level"] for h in result["hours"]}, {"unknown"})
        self.assertEqual(result["order"]["status"], "unknown")

    def test_snow_units_are_checked(self):
        data = {"hourly": {"time": ["2026-12-10T10:00"], "snowfall": [0.2], "temperature_2m": [-1], "dew_point_2m": [-2]},
                "hourly_units": {"snowfall": "mm", "temperature_2m": "°C", "dew_point_2m": "°C"}}
        with self.assertRaises(ValueError):
            winter.parse_snow_forecast(data, {"fetched_at": "2026-12-10T09:00:00Z"})


class Radar(unittest.TestCase):
    def test_projection_round_trip_and_grid_corner(self):
        lat, lon = winter.from_grid(*winter.to_grid(50.0333, 8.5706))
        self.assertAlmostEqual(lat, 50.0333, places=3)
        self.assertAlmostEqual(lon, 8.5706, places=3)
        x, y = winter.to_grid(55.862087108249824, 1.463301510256666)  # DWD upper-left corner
        self.assertLess(abs(x + 500), 2)
        self.assertLess(abs(y - 500), 2)

    def test_cell_motion_and_arrival(self):
        import numpy as np
        fx, fy = winter.to_grid(*winter.FRA)
        col, row = int((fx + 500) // 1000), int((500 - fy) // 1000)
        frames = {}
        for minutes in (0, 60, 120):
            rate = np.zeros((1200, 1100))
            shift = minutes // 2  # 30 km/h towards east
            rate[row - 10:row + 10, col - 100 + shift:col - 70 + shift] = 2.0
            frames[minutes] = rate
        issued = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
        result = winter.radar_cells(frames, issued)
        self.assertEqual(result["cell_count"], 1)
        motion = result["motion"]
        self.assertAlmostEqual(motion["to_deg"], 90, delta=10)
        self.assertAlmostEqual(motion["speed_kmh"], 28, delta=6)
        self.assertEqual([f["minutes"] for f in result["timeline"]], [0, 60, 120])
        self.assertEqual(result["timeline"][1]["kind"], "nowcast")
        self.assertEqual(result["timeline"][1]["cell_count"], 1)
        cell = result["cells"][0]
        self.assertEqual(cell["direction_from_airport"], "W")
        self.assertEqual(cell["arrival"]["basis"], "linear_extrapolation_beyond_nowcast")
        self.assertTrue(120 < cell["arrival"]["minutes"] < 240)


if __name__ == "__main__":
    unittest.main()


class WinterSourcesTests(unittest.TestCase):
    def test_metar_flags_ignore_vicinity_and_recent_weather(self):
        from fra_forecast.winter_sources import metar_flags, wx_from_raw
        self.assertTrue(metar_flags("-FZRA DZ")["freezing"])
        self.assertTrue(metar_flags("-SHSN -SHRA")["snow"])
        self.assertFalse(metar_flags("VCSH BR")["winter_weather"])
        self.assertFalse(metar_flags("-RA")["winter_weather"])
        self.assertEqual(wx_from_raw("METAR EDDF 031250Z 24008KT 4000 -SN BR BKN008 00/M01 Q1012 RESN TEMPO SN"), "-SN BR")
        self.assertIsNone(wx_from_raw("METAR EDDF 112050Z AUTO 24008KT 9999 SCT021 04/01 Q1016 NOSIG"))

    def test_mosmix_parser_converts_kelvin_and_keeps_missing(self):
        import io, zipfile
        from fra_forecast.winter_sources import parse_mosmix
        kml = ('<kml><dwd:IssueTime>2026-12-11T15:00:00.000Z</dwd:IssueTime><dwd:TimeStep>2026-12-11T16:00:00.000Z</dwd:TimeStep>'
               '<dwd:TimeStep>2026-12-11T17:00:00.000Z</dwd:TimeStep>'
               '<dwd:Forecast dwd:elementName="TTT"><dwd:value> 273.15 272.15</dwd:value></dwd:Forecast>'
               '<dwd:Forecast dwd:elementName="wwS"><dwd:value> 12.00 -</dwd:value></dwd:Forecast></kml>')
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("x.kml", kml)
        result = parse_mosmix(buffer.getvalue())
        self.assertEqual(result["issued_at"], "2026-12-11T15:00:00Z")
        self.assertEqual(result["rows"][0]["t2m_c"], 0.0)
        self.assertEqual(result["rows"][1]["t2m_c"], -1.0)
        self.assertEqual(result["rows"][0]["p_solid"], 12.0)
        self.assertIsNone(result["rows"][1]["p_solid"])
        self.assertIsNone(result["rows"][0]["p_freezing"])  # absent element stays missing

    def test_warm_layer_makes_freezing_rain_and_cold_surface_adds_frost(self):
        from fra_forecast.winter import precip_type, service_level
        row = {"temperature_c": -0.5, "dew_point_c": -1.0, "wet_bulb_c": -0.8, "precipitation_mm": 0.4, "snowfall_cm": 0,
               "t850_c": 2.5, "t925_c": 1.0, "surface_temp_c": -0.8}
        self.assertEqual(precip_type(row), "freezing")
        self.assertEqual(service_level(row)[0], "schwer")
        dry = {"temperature_c": 1.0, "dew_point_c": -0.5, "wet_bulb_c": 0.2, "precipitation_mm": 0, "snowfall_cm": 0,
               "t850_c": -4.0, "t925_c": -2.0, "surface_temp_c": -1.5}
        level, reasons = service_level(dry)
        self.assertEqual(level, "leicht")
        self.assertIn("hoar_frost_on_surface", reasons)

    def test_evaluation_scores_only_issued_forecasts_against_metar_hours(self):
        import json, tempfile
        from pathlib import Path
        from fra_forecast.winter_eval import evaluate
        with tempfile.TemporaryDirectory() as folder:
            w = Path(folder, "winter"); w.mkdir()
            metars = [{"time": "2026-12-05T09:50:00Z", "winter_weather": True}, {"time": "2026-12-05T10:50:00Z", "winter_weather": False},
                      {"time": "2026-12-05T14:50:00Z", "winter_weather": False}]
            w.joinpath("metar.jsonl").write_text("\n".join(json.dumps(m) for m in metars))
            run = {"issued_at": "2026-12-05T09:00:00Z", "hours": [
                {"valid_time": "2026-12-05T10:00:00Z", "level": "leicht", "precip_type": "snow", "mosmix": {"p_solid": 60, "p_freezing": 10}},
                {"valid_time": "2026-12-05T11:00:00Z", "level": "leicht", "precip_type": None, "mosmix": {"p_solid": 20, "p_freezing": 0}},
                {"valid_time": "2026-12-05T15:00:00Z", "level": "none", "precip_type": None, "mosmix": None}]}
            duplicate = dict(run, issued_at="2026-12-05T09:20:00Z")  # same hour: ignored
            w.joinpath("features.jsonl").write_text(json.dumps(run) + "\n" + json.dumps(duplicate))
            result = evaluate(folder)
            one = result["leads"]["1"]
            self.assertEqual(one["rule"], {**one["rule"], "n": 1, "events": 1, "hits": 1})
            self.assertAlmostEqual(one["mosmix"]["brier"], 0.09)
            six = result["leads"]["6"]
            self.assertEqual(six["rule"]["n"], 1)
            self.assertEqual(six["rule"]["false_alarms"], 0)
            self.assertEqual(result["coverage"]["event_hours"], 1)
