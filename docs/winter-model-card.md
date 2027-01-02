# Model card: snow-pp-v1 (winter precipitation at FRA)

Status: **provisional**. This is a user-requested extension, not a deliverable of the challenge PDF. Built on 12 Dec 2026.

## What it predicts
- **Output:** P(winter precipitation) at DWD station 01420 (Frankfurt/Main airport) for each of the next 48 hours.
- **Winter precipitation means:** snow, sleet, graupel, ice pellets, freezing drizzle or freezing rain, in the hour ending at the valid time.
- **It is a weather event, not a winter-service order.** Fraport's records and level definitions are not available. The service levels in the app remain placeholder rules.

## How
`P = P(precipitation | ICON) × E[P(snow/ice | T+ε, Td+ε, amount)]`, with ε ~ N(0, σ(lead)).

1. **Type model (perfect prognosis):**
   - Logistic regression on wet-bulb temperature, air temperature, dew point, their spread, log precipitation amount, and hinge terms on wet-bulb and air temperature.
   - Fitted on DWD hourly observations at 01420, October–April:
     - winters 2000/01–2015/16 for fitting;
     - winters 2016/17–2020/21 for choosing the regularisation C (C = 10);
     - Platt recalibration on winters 2021/22–2022/23, because the station switched to automatic present-weather reports in 2022.
2. **Precipitation occurrence:**
   - A logistic calibration of ICON-EU hourly precipitation (that hour, the ±1 h maximum, and lead time) against the station's gauge.
   - Fitted on 18,584 forecast hours from archived ICON-EU runs issued 3 Apr–14 Oct 2026 (Open-Meteo Single Runs).
3. **Temperature uncertainty:**
   - σ is ICON-EU's 2 m temperature RMSE in that period: 1.36 °C (≤ 6 h), 1.50 °C (≤ 12 h), 1.53 °C (≤ 24 h) and 1.65 °C (≤ 48 h).
   - It is integrated with 5-point Gauss–Hermite quadrature.
- **Live inputs:** ICON 2 m temperature, dew point and precipitation (Open-Meteo `icon_seamless`).

## Sources
- **DWD CDC hourly data, station 01420, CC BY 4.0:**
  - `weather_phenomena` (WW: SYNOP ww, later automatic wawa stored as 100 + wawa);
  - `precipitation` (R1, RS_IND and the form WRTR);
  - `dew_point` (TT, TD).
  - Download URLs and SHA-256 hashes are recorded in `fra_forecast/models/snow-pp-v1.json`.
- **Open-Meteo Single Runs API, ICON-EU:** 502 runs at 00/12 UTC, 3 Apr–10 Dec 2026, CC BY 4.0, data from DWD.

## Quality

**Precipitation type on the unseen winters 2023/24–2025/26.** Inputs are observed, so this measures the type decision, not forecast skill. The sample is 3,381 precipitation hours, 323 of them with snow or ice.

| Model | Brier | BSS vs. climatology | CSI | BSS where wet-bulb is −1 to 3 °C |
|---|---|---|---|---|
| Rule: wet-bulb ≤ 1.5 °C (app baseline) | 0.050 | 0.48 | 0.66 | −0.42 |
| Rule: air temperature ≤ 1.0 °C | 0.034 | 0.65 | 0.70 | 0.06 |
| Gradient boosting (comparison) | 0.024 | 0.75 | 0.73 | 0.35 |
| **snow-pp-v1** | **0.022** | **0.77** | **0.76** | **0.40** |

- Reliability is good above 50 %.
- Between 5 % and 40 % it is too high: the event occurred less often than forecast in the automatic-report winters.

**Forecast-time test.**
- Archived ICON-EU runs issued from 15 Oct 2026 (available 3 h after the run start), leads 1/6/8/24 h.
- There are only 0–3 event hours per lead. The scores are **not reliable**.
- For the record, BSS against monthly climatology: +0.10 at 6 h, +0.24 at 8 h, −0.06 at 24 h.

## Key drivers
- Wet-bulb temperature dominates. P(snow/ice if precipitation falls) is about 0.83 at 0 °C, 0.62 at 1 °C, 0.42 at 1.5 °C and 0.20 at 2 °C.
- After that comes the forecast precipitation amount, which drives P(precipitation).

## Limits
- **No vertical profile in training.** Freezing rain behind a warm layer is still detected by the rule baseline, not by this model.
- **Labels are DWD reports.**
  - WW is missing in about two thirds of the hours; those hours are skipped.
  - WRTR cannot show freezing rain.
- **The precipitation calibration and σ come from April–October,** mostly summer.
- **Live inputs differ from the training inputs:** the live forecast uses ICON-D2/EU (`icon_seamless`), while the calibration used ICON-EU.
- **Converting it into service orders** needs Fraport's records, level definitions and costs.

## Companion model: snow-mos-v3 (6-hour window, built, awaiting training)
- **What changes against v2:** v3 adds the ICON weather code and cloud cover, plus GFS and ECMWF snowfall, precipitation and temperature as inputs. ECMWF is used only within 12 h.
- **Leave-one-winter-out result of the same variant in the experiment:**
  - BSS 0.42 / 0.40 / 0.34 against v2's 0.31 / 0.30 / 0.26.
  - CSI 0.51 / 0.42 / 0.37 against v2's 0.30 / 0.32 / 0.34.
- **Status:** v3 replaces v2 live once `snow-mos-v3.json` is trained. Details: `docs/winter-service.md`.

## Companion model: snow-mos-v2 (6-hour window)
- **Output:** P(winter precipitation within the next 6 hours) at FRA, as `hours[].ml.p_winter_6h`. snow-pp-v1 stays the hourly value.
- **How:** logistic regression on 6-h block features of the ICON forecast, including snow-pp-v1 hourly probabilities. Trained on archived icon_seamless runs 0–2 days ahead (Open-Meteo Previous Runs API, from March 2024) at 25 DWD lowland stations within 160 km of FRA.
- **Quality at FRA, leave one winter out (2024/25–2026/27):** BSS 0.31 / 0.30 / 0.26 at about 0–3 h / 24 h / 48 h, against 0.19 / 0.14 / 0.13 for snow-pp-v1 and 0.16 / 0.16 / 0.12 for ICON snowfall. Details: `docs/winter-service.md` and `fra_forecast/models/snow-mos-v2-evaluation.json`.
- **Limits:** 99 FRA event blocks; lead times approximate (run publication delay not checked); the label is an observed weather event, not a service order.
