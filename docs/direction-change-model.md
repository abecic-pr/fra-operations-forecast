# Direction-change model (26 Dec 2026)

`fra_forecast/direction_change.py` gives the probability that the operating direction (07/25) changes within 24 hours, the chance per hour and the span holding the middle 80 %. It is live in the console (`#ops`, view Decisions) through `GET /api/direction-change`, see `docs/app-data.md`. It does not replace `operations-v3`.

## What it learned

The chance per hour that a direction is given up, from the tailwind on it. With the same tailwind, 25 is kept much longer than 07:

| Tailwind on the direction in use | 25 → 07 | 07 → 25 |
|---|---|---|
| −2 kt (headwind) | 0.4 % | 3 % |
| 0 kt | 2 % | 15 % |
| 2 kt | 9 % | 49 % |
| 4 kt | 38 % | 87 % |
| 5 kt | 64 % | 95 % |

The challenge rule treats both directions alike and changes at any lasting tailwind. That explains most of its false alarms.

## Data and split

- **Direction:** landings and take-offs on the three parallel runways, from recorded ADS-B positions (adsb.lol, ODbL 1.0). 262 days from 1 Apr to 25 Dec 2026, 223,852 movements, 123 changes, 25 of them overnight. 7 days are missing in the archive. This is observed runway use, not an official direction log.
- **Training:** 1 Apr to 2 Oct, 3,219 hours with 94 changes, with measured wind (DWD station 1420).
- **Selection:** October, 229 ICON-D2 runs. Here the wind was calibrated and the alert threshold (70 %) chosen.
- **Test:** 1 Nov to 25 Dec, 439 runs. Every run counts from its real publication time, measurements from 20 minutes after they were taken.

The ICON-D2 wind at the grid point next to the airport follows the station closely (correlation 0.96) but reaches only about 60 % of the along-runway component. The model maps it to the station first. Other parts of the product that read this grid point directly should check for the same effect.

## Test result

| 1 Nov to 25 Dec 2026 | Challenge rule | Model |
|---|---|---|
| False alerts | 68 of 182 (37 %) | 16 of 112 (14 %) |
| Brier score, change within 24 h (lower is better) | 0.197 | 0.084 |
| Change inside a 3 h span, newest run at least 3 h ahead | 9 of 18 | 12 of 18 |
| Change inside the model's 80 % span (median 7 h wide) | – | 17 of 18 |

Always giving the average frequency scores 0.202, so the rule is hardly better than that. Below 10 %, 2 of 172 forecasts were followed by a change; from 90 %, 82 of 87 were. Between 70 and 90 % the model is too sure: 13 of 25.

## Limits

- **Better at whether than at when.** With the version frozen before the test the 3 h hits were 10 of 18 (false alerts 17 of 114). The figures above include one later fix: the night closure now follows local time. Daytime changes alone were 3 of 10 for both the frozen model and the rule.
- **The wind band is too narrow.** The 10-90 % range of the October error paths held 72 % of the measured hours in the test period (76 % up to 6 h ahead, 67 % from 18 h), not 80 %. Label it with the measured share.
- 18 changes are few, and runs on one day are not independent. The 19th change came 1 h 41 min after another and could not be scored.
- 16 of the 55 test days had been looked at before, in an earlier replay of the rule.
- 18 Dec was missed: the change came at 15:01, the span began at 17:00.
- The night is invisible: an overnight change is dated to the first movement in the morning.
- Traffic, noise-abatement rules and staffing are not inputs.

Rebuild with `scripts/direction_change_model.py` (`days`, `runs`, `train`, `evaluate`). Scores: `fra_forecast/models/direction-change-v1-evaluation.json`.

## DWD ensemble beside the model (26 Dec 2026)

ICON-D2-EPS gives 20 runs of the same model. They are shown next to the tested probability and do not change it, because they cannot be tested against past changes yet: Open-Meteo returned only the last 3 days, DWD keeps 24 hours.

A first check over 86 hours (23 to 26 Dec 2026, mostly the first hours of each run) compared the runs with station 1420. If the runs described the full uncertainty, about 81 % of the measured hours would lie between the 2nd lowest and the 2nd highest run:

| Runs | Hours inside | Mean spread |
|---|---|---|
| As delivered | 14 % | 0.6 kt |
| With the station calibration | 56 % | 1.0 kt |

The model's own band held 72 % in its test, over other days and up to 24 hours ahead, so the two numbers are not a like-for-like comparison. They are reason enough not to replace the band with the ensemble. The runs show where forecasts disagree, not how large the error at the airport is.

**Next step for a tested use:** store every ensemble run from now on. Once enough changes are recorded, test on later days whether the spread improves the band or the probability.
