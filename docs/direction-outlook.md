# 4-day outlook of the operating direction (30 Dec 2026)

`fra_forecast/direction_outlook.py` gives, for every hour of operation up to 96 hours ahead, the chance that 07 is in use. It is an outlook beside the 24-hour warning in `direction_change.py`: it raises no alert and does not date a change.

## Method

**Model v2 (current, `direction-outlook-v2.json`)** takes its uncertainty from the ECMWF ensemble. Section "Version 2" below. **Model v1** is described here and takes over if the ensemble is missing or older than 26 hours.

- **Wind:** ECMWF IFS 0.25 degree, grid cell 50.00 N 8.50 E, 3-hourly components, interpolated to hours and mapped linearly to DWD station 1420.
- **Chance of 07:** logistic model on the wind of the hour, the mean of the last 6 hours, both also with lead time, and the direction in use when the run came out, fading over a day.
- **Ranges:** quantiles of the calibration errors, growing with lead time.
- **Direction:** recorded landings and take-offs on the parallel runways (adsb.lol), as in `docs/direction-change-model.md`. Only hours with a movement count.

Trained on target hours from 28 Sep to 31 Oct 2026. Each run counts from its real publication time.

## Test of v1, 219 runs from 1 Nov to 25 Dec 2026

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

**Beside the 24-hour warning (v1):** at 431 moments in the test period the outlook called for a change within a day 5 times while the warning was below 40 % (3 days, 1 change came). The console names such a contradiction.

## Version 2: uncertainty from the ensemble

v1 widened its range by a third from day 1 to day 4, the same in every weather. The measured error does grow about that much on average, but it differs far more between situations. The 51 runs of the ECMWF ensemble show which one it is:

| Spread of the 51 runs | 0.7 kt | 0.9 kt | 1.2 kt | 1.6 kt | 2.7 kt |
|---|---|---|---|---|---|
| Wind error (RMSE) | 1.6 kt | 2.1 kt | 2.4 kt | 2.7 kt | 3.6 kt |

- **Ensemble:** ECMWF IFS Europe, 9 km, hourly, cell 50.02 N 8.64 E, 00 and 06 UTC only, through Open-Meteo on AWS. Each ECMWF run is paired with the newest ensemble run published before it (up to 13.5 h older in the test).
- **Wind:** midway between the single run and the ensemble mean. **Range:** grows with the spread. **Chance:** the wind's log odds are divided by `sqrt(1 + (0.443 x spread)^2)`, so runs that lie apart move it towards 50 %. Lead time acts through the spread.
- **Fit:** November 2026. It could not be fitted earlier, the archive starts on 31 Oct 2026.

**Test, November scored by a fit on December and the reverse, 31 Oct to 25 Dec:**

| Lead time | Right hours | Brier v2 | Brier v1 | Inside 80 / 50 % range |
|---|---|---|---|---|
| to 24 h | 94 % | 0.047 | 0.049 | 78 / 47 % |
| 24 to 48 h | 94 % | 0.045 | 0.052 | 79 / 49 % |
| 48 to 72 h | 93 % | 0.051 | 0.055 | 81 / 50 % |
| 72 to 96 h | 91 % | 0.059 | 0.073 | 82 / 51 % |

The model in use (fit on November) reached 96, 97, 97 and 93 % right hours in December, a month with fewer doubtful days. The console names the lower figures of the table.

| Named chance of being wrong | Hours | Wrong |
|---|---|---|
| to 5 % | 11,528 | 1 % |
| 5 to 15 % | 1,425 | 14 % |
| 15 to 30 % | 973 | 29 % |
| 30 to 50 % | 944 | 42 % |

- Named chances between 5 and 30 % were somewhat too sure. A further discount found within the training month helped in one direction of the test and hurt in the other, so it was left out.
- The console shows nothing finer than "under 5 %" and "over 95 %": 55 days cannot tell 1 % from 4 %.
- Six forms were compared on the same two months, so the gain over v1 is slightly flattering.

**From run to run** (December, runs about 6 h apart, direction in use held fixed): for hours with a chance between 5 and 95 % the next run moved it by 5 to 6 points on average on days 1 and 2, 7 on day 3 and 12 on day 4 (counted by the lead time of the newer run); one in ten moved by more than 14, 13, 18 and 26 points. The console draws the run before as a dashed line and names the hour that moved most, but only beyond 1.17 times these limits (`evaluation.run_to_run`, `named_from`): with some 80 hours per run, 29 % of 99 December run pairs had at least one hour beyond the plain limits, 20 % beyond the raised ones. Both runs are read with the ensemble that was the newest at their time and with the direction in use now, so only the weather moves the chance.

Rebuild with `scripts/direction_outlook_model.py` (`ensemble`, `spread`).

## The next hours (v2.1, 31 Dec 2026)

Up to v2 the band was as wide for the next hour as for the hour in 20 hours. For that forecast it was true: the ECMWF wind misses the station by 2.3 kt at either distance, because it does not know what is being measured. Now the miss over the last hour of readings (at least 4, the last one at most 90 minutes old) corrects the hours ahead by the share `0.83 * exp(-k / 4.2 h)`, and the band narrows by `sqrt(1 - share²)`. The corrected wind also enters the chance.

Fitted on November, scored on December (every hour as a start, 24 h a day):

| Hours ahead | Error before | Error now | Inside the band (80 % claimed) |
| --- | --- | --- | --- |
| under 1 | 2.3 kt | 1.3 kt | 77 % |
| 1 to 2 | 2.3 kt | 1.7 kt | 78 % |
| 2 to 3 | 2.3 kt | 1.9 kt | 75 % |
| 3 to 6 | 2.3 kt | 2.1 kt | 76 % |
| 6 to 12 | 2.2 kt | 2.2 kt | 77 % |
| 12 to 24 | 2.3 kt | 2.2 kt | 78 % |

Fitted on December and scored on November, the gain has the same size (first hour 2.1 to 1.2 kt) and 80 to 84 % are inside the band. The Brier score of the chance in December falls from .038 to .031 in the first hour, .040 to .034 in hours 2 and 3 and .042 to .039 in hours 4 to 6; beyond 12 hours nothing changes. Putting the measured wind into the 6-hour mean as well made the first hours worse and was left out; that choice was made on December itself. This test takes readings up to the start hour. With readings 20 minutes old, as in operation, the first hour of December still has 76 % inside a band of ±1.6 kt (before: 73 % inside ±2.5 kt). It varies with the time of day: over the first 6 hours 71 % for starts at 09 UTC, 91 % at 06 UTC. Without recent readings the forecast is that of v2. The table by day above was made without the correction.

Rebuild with `scripts/direction_outlook_model.py near`, after `spread`.

## Look back

`fra_forecast/direction_past.py` rebuilds the outlook of a past day as it stood at 09:00 UTC, from the ECMWF runs published by then, and puts the measured wind (DWD station 1420, hourly mean of at least 4 checked readings; the correction of the next hours uses readings up to 08:40 only, as they reach the server later) and the direction in use beside it. Nothing is stored: runs and measurements are read from their archives on request.

- Days start on 1 December 2026, because the model learned from November.
- The direction in use comes from recorded movements until 25 December 2026 (`fra_forecast/models/direction-log.json`), then from the reported direction since it holds. After the next two changes there will be days in between that nobody recorded; they are refused, or shown without the direction, rather than guessed. A lasting record needs storage.
- "Wind off by" is the mean absolute error, "inside the band" counts hours in the range for 8 of 10, "direction right" takes 50 % as the border. All three count hours of operation only.
- The 24-hour change forecast has no look back.

## Limits

- One autumn and winter, 34 training days. Hours of one day and overlapping runs are not independent, so the 15,210 test hours are far fewer independent cases. Spring and summer are untested.
- The horizon of 4 days was chosen after a first look at the same test period with one run a day: 82 % right hours on day 5, 76 % on day 7.
- It scores the direction per hour, not the time of a change.
- Two archived runs were missing because of a reset connection (7 Oct 12 UTC, 1 Nov 18 UTC).
- Night closure, noise-abatement rules and traffic are not inputs.

Rebuild with `scripts/direction_outlook_model.py` (`runs`, `train`). Scores are stored in `fra_forecast/models/direction-outlook-v1.json`.

## Deployment

`omfiles` (3.6 MB) pushed the Vercel function over its limit of 225 MB. scikit-learn, unused in Git deployments, therefore moved to `requirements-ml.txt`, and `vercel.json` leaves out files that only training reads. A packaged deployment with trained wind models needs an extra step, see `docs/deployment.md`.
