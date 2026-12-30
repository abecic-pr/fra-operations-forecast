# 4-day outlook of the operating direction (30 Dec 2026)

`fra_forecast/direction_outlook.py` gives, for every hour of operation up to 96 hours ahead, the chance that 07 is in use. It is an outlook beside the 24-hour warning in `direction_change.py`: it raises no alert and does not date a change.

## Method

- **Wind:** ECMWF IFS 0.25 degree, grid cell 50.00 N 8.50 E, 3-hourly components, interpolated to hours and mapped linearly to DWD station 1420.
- **Chance of 07:** logistic model on the wind of the hour, the mean of the last 6 hours, both also with lead time, and the direction in use when the run came out, fading over a day.
- **Ranges:** quantiles of the calibration errors, growing with lead time.
- **Direction:** recorded landings and take-offs on the parallel runways (adsb.lol), as in `docs/direction-change-model.md`. Only hours with a movement count.

Trained on target hours from 28 Sep to 31 Oct 2026. Each run counts from its real publication time.

## Test, 219 runs from 1 Nov to 25 Dec 2026

| Lead time | Right hours | Direction at issue kept | Brier | Brier, always the mean | Inside light / dark range |
|---|---|---|---|---|---|
| to 24 h | 92 % | 84 % | 0.053 | 0.244 | 79 / 49 % |
| 24 to 48 h | 92 % | 73 % | 0.059 | 0.242 | 81 / 50 % |
| 48 to 72 h | 92 % | 62 % | 0.063 | 0.240 | 78 / 49 % |
| 72 to 96 h | 90 % | 58 % | 0.079 | 0.237 | 78 / 47 % |

| Chance of 07 | Hours | 07 in use |
|---|---|---|
| to 10 % | 7,261 | 2 % |
| 10 to 30 % | 820 | 23 % |
| 30 to 70 % | 1,262 | 40 % |
| 70 to 90 % | 983 | 69 % |
| from 90 % | 4,884 | 96 % |

**Beside the 24-hour warning:** at 431 moments in the test period the outlook called for a change within a day 5 times while the warning was below 40 % (3 days, 1 change came). The console names such a contradiction.

## Limits

- One autumn and winter, 34 training days. Hours of one day and overlapping runs are not independent, so the 15,210 test hours are far fewer independent cases. Spring and summer are untested.
- The horizon of 4 days was chosen after a first look at the same test period with one run a day: 82 % right hours on day 5, 76 % on day 7.
- It scores the direction per hour, not the time of a change.
- Two archived runs were missing because of a reset connection (7 Oct 12 UTC, 1 Nov 18 UTC).
- Night closure, noise-abatement rules and traffic are not inputs.

Rebuild with `scripts/direction_outlook_model.py` (`runs`, `train`). Scores are stored in `fra_forecast/models/direction-outlook-v1.json`.

## Deployment

`omfiles` adds 3.6 MB to the Vercel function, whose limit is 225 MB; the Python packages alone take about 213 MB. `vercel.json` therefore leaves out files that only training reads (`*-blocks.json`, `snow-mos-experiments*`, `scripts`, `docs/images`). The next larger dependency will not fit without removing another.
