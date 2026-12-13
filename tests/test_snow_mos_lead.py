import unittest
from datetime import date, datetime, timedelta

from fra_forecast import archive_probe, snow_ml, snow_mos, snow_mos_lead as lead, snow_mos_v3 as v3
from fra_forecast.domain import UTC, iso

PP = snow_ml.load_artifact()


class Timing(unittest.TestCase):
    def test_latest_run_never_uses_a_run_published_after_issue(self):
        issue = datetime(2025, 1, 10, 2, tzinfo=UTC)           # ICON-D2 00Z run usable at 02Z
        self.assertEqual(lead.latest_run(issue, 5), datetime(2025, 1, 9, 18, tzinfo=UTC))   # GFS 18Z usable 23Z
        self.assertEqual(lead.latest_run(issue, 7), datetime(2025, 1, 9, 18, tzinfo=UTC))   # ECMWF 18Z usable 01Z
        self.assertEqual(lead.latest_run(datetime(2025, 1, 10, 13, tzinfo=UTC), 7), datetime(2025, 1, 10, 6, tzinfo=UTC))

    def test_runs_only_in_the_cold_months(self):
        runs = list(lead.runs_between(date(2025, 4, 30), date(2025, 5, 1)))
        self.assertTrue(all(r.month == 4 for r in runs))
        self.assertEqual(len(runs), 3)                          # 30 Apr 00/06/12Z; the 18Z run's blocks are in May

    def test_parse_one_and_several_locations(self):
        loc = {"hourly": {"time": ["2025-01-10T01:00"], "temperature_2m": [-1.0], "precipitation": [None]}}
        self.assertEqual(lead.parse_locations(loc, ("temperature_2m", "precipitation")), [{"2025011001": {"t": -1.0}}])
        self.assertEqual(len(lead.parse_locations([loc, loc], ("temperature_2m",))), 2)

    def test_nearest_stations_start_with_fra(self):
        self.assertEqual(lead.nearest_stations(3)[0][0], snow_mos.FRA)
        self.assertEqual(len(lead.nearest_stations()), len(snow_mos.STATIONS))


@unittest.skipIf(PP is None, "snow-pp-v1 artifact missing")
class Rows(unittest.TestCase):
    def setUp(self):
        self.run = datetime(2025, 1, 10, 0, tzinfo=UTC)
        hrs = [self.run + timedelta(hours=k) for k in range(1, 25)]
        self.icon = {h.strftime("%Y%m%d%H"): {"t": -1.0, "td": -2.0, "p": 0.6, "snow": 0.4, "wc": 73, "cc": 90.0} for h in hrs}
        self.other = {h.strftime("%Y%m%d%H"): {"t": -2.0, "p": 0.5, "snow": 0.3} for h in hrs}
        self.hours = {h.strftime("%Y%m%d%H"): {"wrtr": 7, "rs_ind": 1, "r1": 0.3} for h in hrs}

    def test_leads_and_ecmwf_cut_off(self):
        rows = lead.lead_rows(snow_mos.FRA, self.hours, PP, self.run, "icon_d2", self.icon, {"gfs": self.other, "ecmwf": self.other})
        self.assertEqual([r["lead_h"] for r in rows], [4.0, 10.0, 16.0])
        flag = v3.FEATURES.index("ecmwf_available")
        self.assertEqual([r["v"][flag] for r in rows], [1.0, 1.0, 0.0])
        self.assertIn("base", rows[0])

    def test_training_row_equals_live_features(self):
        """A single-run row and the live path give the same vector for the same forecast hours and lead."""
        row = lead.lead_rows(snow_mos.FRA, self.hours, PP, self.run, "icon_d2", self.icon, {"gfs": self.other, "ecmwf": self.other})[1]
        start = datetime.strptime(row["start"], "%Y%m%d%H").replace(tzinfo=UTC)
        window = [{"valid_time": iso(start + timedelta(hours=k)), "temperature_c": -1.0, "dew_point_c": -2.0, "precipitation_mm": 0.6,
                   "snowfall_cm": 0.4, "weather_code": 73, "cloud_cover_pct": 90.0} for k in range(1, 7)]
        live_other = {iso(datetime.strptime(s, "%Y%m%d%H").replace(tzinfo=UTC)): r for s, r in self.other.items()}
        x = v3.live_features(PP, window, {"gfs": live_other, "ecmwf": live_other}, row["lead_h"] + 3)
        for a, b in zip(row["v"], x):
            self.assertAlmostEqual(a, b, places=6)


class Probe(unittest.TestCase):
    def test_earliest_by_binary_search(self):
        first = date(2023, 3, 7)

        class Fake(archive_probe.Probe):
            def available(self, kind, model, day, run_hour=0):
                self.requests += 1
                return day >= first
        p = Fake(None, progress=lambda *a, **k: None)
        self.assertEqual(p.earliest("single", "icon_d2", date(2026, 12, 1)), first)
        self.assertLess(p.requests, 20)

    def test_recommendation_prefers_the_longer_icon_archive(self):
        archives = {"single": {"icon_d2": {"first_day": "2024-03-01", "variables": ["temperature_2m", "dew_point_2m", "precipitation"]},
                               "icon_eu": {"first_day": "2023-01-01", "variables": ["temperature_2m", "dew_point_2m", "precipitation"]},
                               "gfs_global": {"first_day": None}}}
        self.assertIn("icon_eu (from 2023-01-01)", archive_probe.recommend(archives))


if __name__ == "__main__":
    unittest.main()


def test_skill_is_undefined_without_events():
    from fra_forecast import snow_mos_lead as lead
    ref = {"brier": 0.01, "events": 0}
    assert lead.skill({"n": 10, "brier": 0.0}, ref)["bss"] is None
    assert lead.skill({"n": 10, "brier": 0.005}, {"brier": 0.01, "events": 2})["bss"] == 0.5
