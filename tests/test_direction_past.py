import unittest
import urllib.error
from unittest import mock

from fra_forecast import direction_outlook as O, direction_past as P
from fra_forecast.direction_change import HOUR, iso, _unix

NOON = _unix("2026-12-27T09:00:00Z")


def run(at, published, v=5.0):
    times = [_unix(at) + 3 * HOUR * k for k in range(40)]
    return {"run": at, "published": published, "times": [iso(t) for t in times], "u": [v] * 40, "v": [0.0] * 40}


class PastTests(unittest.TestCase):
    def test_only_runs_published_by_then_are_used(self):
        created = {"2026/12/27/0600Z/": "2026-12-27T13:00:00Z", "2026/12/27/0000Z/": "2026-12-27T09:30:00Z", "2026/12/26/1800Z/": "2026-12-27T01:06:00Z"}
        def meta(path):
            key = path[len(O.ECMWF):-len("meta.json")]
            if key not in created:
                raise urllib.error.HTTPError(path, 404, "missing", {}, None)
            return {"created_at": created[key]}
        with mock.patch.object(O, "_json", meta):
            self.assertEqual(P.newest(O.ECMWF, 6, lambda f: f, NOON, O.KEEP_S), O.ECMWF + "2026/12/26/1800Z/")

    def test_direction_is_never_guessed_between_the_records(self):
        log = {"from": "2026-12-01T00:00:00Z", "until": "2026-12-25T21:00:00Z", "start": "25", "changes": [["2026-12-03T07:00:00Z", "07"], ["2026-12-07T12:00:00Z", "25"]]}
        at = lambda t, r=None: P.direction_at(_unix(t), r, log)
        self.assertEqual([at("2026-12-02T09:00:00Z"), at("2026-12-04T09:00:00Z"), at("2026-12-20T09:00:00Z")], ["25", "07", "25"])
        reported = {"operating_direction": "07", "since": "2026-12-28T10:00:00Z"}
        self.assertIsNone(at("2026-12-27T09:00:00Z", reported))
        self.assertEqual(at("2026-12-28T11:00:00Z", reported), "07")

    def test_future_hours_have_no_truth_and_do_not_count(self):
        now = NOON + 5 * HOUR
        measured = {NOON + HOUR * k: -3.0 for k in range(-3, 90)}
        out = P.compose(run("2026-12-27T00:00:00Z", "2026-12-27T08:00:00Z"), None, measured, {"operating_direction": "25", "since": "2026-12-25T10:00:00Z"}, NOON, now)
        hours = out["outlook"]["hours"]
        self.assertEqual(sum(h["measured_25_kt"] is not None for h in hours), 5)
        self.assertEqual(sum(h["used"] is not None for h in hours), 5)
        self.assertEqual((out["score"]["wind_hours"], out["score"]["direction_hours"]), (5, 5))
        self.assertAlmostEqual(out["score"]["wind_off_kt"], round(abs(-3 - hours[0]["tailwind_25_kt"]), 1), places=1)

    def test_days_the_model_learned_from_are_refused(self):
        for day in ("2026-11-20", "2026-12-27", "x", ""):
            with self.assertRaises(LookupError):
                P.snapshot("", day, {}, now=NOON)


if __name__ == "__main__":
    unittest.main()
