# Winter service layer (provisional extension)

Requested by Philipp on 11 December 2026. This is a user-requested extension, not a deliverable of the challenge PDF. Fraport distinguishes the winter-service levels *leicht*, *mittel* and *schwer*. The service must be ordered at least 8 hours in advance.

## Implemented

- `fra_forecast/winter.py` runs during every refresh and writes `winter.json` (compact JSON, about 120 KB). The API serves it at `/api/winter`, schema `winter-0.1`. `forecast.json` is unchanged.
- **Snow forecast:** Open-Meteo hourly data, `models=icon_seamless` (ICON-D2, then ICON-EU), 48 h, point DWD 01420. The fields are temperature, dew point, precipitation (mm), snowfall (cm), snow depth (m), freezing level (m) and weather code. Units are checked. The wet-bulb temperature is derived from temperature and dew point (Stull 2011).
- **Radar:**
  - Source: DWD RADVOR RV composite, `https://opendata.dwd.de/weather/radar/composite/rv/`. It covers 5-minute precipitation at 1 km resolution, with an analysis and a nowcast to +120 min, delivered as HDF5. It requires `h5py`.
  - Only provenance is stored: URL, fetch time and SHA-256. The roughly 4 MB file is not stored.
  - Precipitation areas of at least 0.1 mm/h anywhere in the composite (Germany and its borders) become cells, on a 4 km pooled grid (minimum 32 km²). The 150 nearest cells are sent; each timeline frame keeps its 60 largest. Each cell has an outline, area, maximum and mean rate, distance and direction from the airport.
  - One regional motion vector is estimated as the shift between the analysis and the +60 min nowcast. For each cell this gives an outline at +60 min and the time the cell would cover FRA. Arrivals after 120 min are linear extrapolation and are labelled as such.
  - `airport_nowcast` gives the precipitation within 5 km of FRA in 5-minute steps for the next 2 h.
- **Rule baseline (`winter_rules_v0_provisional`):** the thresholds are placeholders until Fraport's definitions are available.
  - *schwer*: freezing precipitation, or at least 1 cm/h of snow.
  - *mittel*: at least 0.3 cm/h of snow, or snow or sleet with at least 0.5 mm/h.
  - *leicht*: light snow or sleet, precipitation at or below 0.5 °C, frost or ice risk (T ≤ 0 °C and dew-point spread ≤ 1 K), lying snow, or radar nowcast precipitation with a wet-bulb temperature ≤ 1.5 °C.
  - Missing data gives `unknown`, never `none`.
- **Ordering:** order by = the first hour at or above *mittel*, minus 8 h. The status is `order_by`, `too_late`, `no_order_needed` or `unknown`.
- **Map, split screen:** the snowflake button, or "Snow radar & winter service" under Map layers, opens a split screen. The design was agreed in the canvas first.
  - The left half keeps the airport map with the wind overlay. A label at the airport shows the winter-service level for the selected hour, next to the wind-speed label. A legend shows the level, the order status and the radar nowcast at the airport.
  - The right half is a second map of the region. It shows the radar cells, their +60 min outlines and motion arrows, and FRA. It has a header with the radar time, the cell count and the motion, plus ✕ to close.
  - A sheet at the bottom lists the three most relevant cells, sorted by arrival at FRA and then by distance.
  - **Time slider:** play, step and a range from −60 to +120 min in 15-minute steps. Past frames (−60…−15 min) are measured DWD RADOLAN RY composites (`https://opendata.dwd.de/weather/radar/radolan/ry/`, RATE mm/h, same 1 km grid, about 85 KB each; only provenance is stored). +15…+120 min are the RV nowcast. "Now" shows the full cell view with motion; other steps show that frame's cells only. Labels say *Measured* or *Nowcast*. Data: `radar.timeline[]` with `minutes`, `valid_time`, `kind`, `cell_count` and up to 30 `cells` per frame (outline at 3 decimals). A missing RY frame is skipped, not filled.
  - The right map shows Germany (Natural Earth 1:50m outline, public domain, `public/data/germany.geojson`); everything outside is darkened.
  - The split is resizable: drag the yellow handle (22–78 %), use the arrow keys on it, or double-click to reset to 50 %.
  - On screens up to 900 px wide, the two halves are stacked and the handle drags vertically.
- **Dashboard tab "Winter service"** (`#winter`, design from the canvas): next order with deadline countdown, events (contiguous hours ≥ light, deadline = first hour ≥ moderate − 8 h), a 48 h timeline per level with the +8 h order limit, the selected hour's drivers, data sources with live status, and the proposed source weighting. Probability shows "—": the rule baseline gives no calibrated probability. The weighting bars are a labelled proposal and do not feed the rule baseline.
- **More data, connected 11 Dec 2026** (`fra_forecast/winter_sources.py`). Every source is optional: if one fails, the rest still run and the failure is noted.
  - **DWD MOSMIX_L 10637** (KMZ, latest run): T, dew point, 5 cm T, precipitation and the probabilities of precipitation (wwP), solid (wwS), freezing (wwZ) and fog (wwF). Kelvin → °C; "-" → null. Stored per hour as `hours[].mosmix`; issue time, URL and hash in `mosmix`. It is DWD's forecast, shown and scored as a **benchmark**, not as our model.
  - **ICON profile:** `temperature_850hPa`, `temperature_925hPa` and `soil_temperature_0cm` from the same icon_seamless request → `t850_c`, `t925_c`, `surface_temp_c`, `warm_layer` (max of T925/T850 > 0.5 °C over a ground ≤ 0 °C). New rule codes: `freezing` type with precipitation ≥ 0.05 mm and a warm layer at T ≤ 1 °C; `hoar_frost_on_surface` (ground ≤ 0 °C and dew point ≥ ground); `refreezing_wet_surface`.
  - **Observed** (`observed` in `winter.json`): latest METAR with parsed present-weather flags (VC ignored), METARs of the last 24 h, and the DWD 10-minute `now` data of 01420 (T 2 m, T 5 cm, humidity, dew point, precipitation), marked `provisional_not_quality_controlled`.
  - **METAR log:** AWC returns about the last 15 days; refreshes merge them into the append-only `winter/metar.jsonl`.
  - **Regional field** (`winter-field.json`, `/api/winter-field`, schema `winter-field-0.1`): ICON T, wet-bulb, precipitation and snowfall on a 6 × 6 grid over Germany for 48 h, refreshed at most every 55 min (Open-Meteo request limit).
- **Layers:** the map's Observations layer (Map layers → "Observations (METAR · DWD)") shows the METAR card at EDDF and the station card at 01420. In the split screen, chips toggle "Radar cells" and "Snow line · ICON"; the field follows the radar slider time, otherwise the selected forecast hour.
- **Dashboard:** "Observed now" panel; DWD P(snow) and P(freezing) rows under the timeline; hour detail with 850/925 hPa, ground temperature, warm layer and the MOSMIX values; an evaluation table.
- **Evaluation** (`fra_forecast/winter_eval.py`, `winter-evaluation.json`, `/api/winter-evaluation`, schema `winter-evaluation-0.1`). It runs after every refresh.
  - Label: a METAR within the hour ending at the valid time reports snow, freezing precipitation, ice pellets, graupel or freezing fog. `label_kind = observed_weather_proxy_not_service_record`.
  - Forecasts: the first logged issue per valid hour and source, only if issued before the hour; leads 1 / 6 / 24 h.
  - Models: rule baseline (level ≥ light), ICON precipitation type, MOSMIX P(solid) + P(freezing), and in-sample climatology.
  - Scores: n, events, hits, misses, false alarms, POD, FAR, CSI, Brier, BSS against climatology. A warning appears below 20 event hours.
  - Backfill (needs Open-Meteo Single Runs and IEM, both refused here): `python -m fra_forecast.winter_eval --metar-days 60 --backfill-days 40`. It uses archived ICON-EU runs, available 3 h after their start (assumption), and writes `winter/backfill.jsonl`.
- **Model inputs:** every refresh appends the hourly inputs and radar features to `winter/features.jsonl`. This is a training-ready input log. It contains no labels.

## Snow model `snow-pp-v1` (12 Dec 2026, provisional)

Model card: `docs/winter-model-card.md`. Code: `fra_forecast/snow_ml.py`. Coefficients and evaluation are committed as JSON in `fra_forecast/models/` (about 20 KB, no scikit-learn at runtime). Rebuild with `python -m fra_forecast.snow_ml --data-dir data`, which downloads the DWD history and about 500 ICON-EU runs into a cache.

- **Target:** winter precipitation at DWD 01420 in the hour ending at the valid time. This covers snow, sleet, graupel, ice pellets and freezing drizzle or rain. It is a weather event, **not** a Fraport service order.
- **Output:** `hours[].ml = {p_winter_precip, p_precip, p_winter_if_precip}`, plus metadata in `ml`. The rule-based level and order stay unchanged, and `hours[].probability` (service level) stays null.
- **Dashboard:** the hero shows the highest P in 48 h. A yellow "ML" row sits in the timeline. The hour detail breaks P into its factors. The "Snow model" section shows the curve and both tests. The live log evaluation also scores `ml`.

## Forecast-trained model `snow-mos-v2` (12 Dec 2026, trained, provisional, live)

`fra_forecast/snow_mos.py` learns from archived icon_seamless forecasts. They come from the Open-Meteo Previous Runs API: the newest run (day 0) and the runs 1 and 2 days earlier.

v1 was run on Philipp's Mac and was not adopted. Its probabilities beat the rule at 1–2 days, but it did not clearly beat snow-pp-v1, and it found only about 1 in 5 events at the 50 % threshold. v2 changes three things and adds data:
- **6-hour blocks:** the target is winter precipitation in any hour of a 6-h block (00–06, 06–12, 12–18, 18–24 UTC). This is less sensitive to timing errors than single hours. Live output is `hours[].ml.p_winter_6h`, for the 6 h starting at that hour.
- **Leave one winter out:** each FRA test winter (2024/25, 2025/26, and 2026/27 from 15 Oct) is predicted by a model fitted on all other winters at all stations. March–April 2024 (winter 2023/24) is used for training only. 2026/27 starts at 15 Oct so it does not overlap the snow-pp-v1 precipitation calibration.
- **Thresholds:** POD, FAR and CSI from 5 % to 50 %. The best-CSI threshold is reported per lead. The final threshold needs Fraport's costs of a missed or an unnecessary order.
- **25 DWD stations** within 160 km of FRA and below 400 m add training blocks. Their labels come from the same DWD hourly products as FRA. Scores are reported for FRA only.

The archive cannot give more years: values are filled from about March 2024. The 850 hPa temperature returns HTTP 400 there, so v2 does not use it.
- **Features (per block):** snow-pp-v1 logit of the wettest hour, maximum hourly snow-pp-v1 probability, summed and maximum precipitation, wet-hour fraction, ICON snowfall fraction, minimum and mean wet-bulb, lead in days.
- **Comparators:** monthly climatology, rule type, ICON snowfall with precipitation, snow-pp-v1 (any hour in the block).
- **Result (trained on Philipp's Mac, 12 Dec 2026):** 174,051 training blocks (three leads), 8,403 with winter precipitation, 25 stations. FRA test: 1,919 blocks per lead, 99 with winter precipitation.

  | BSS vs monthly climatology, FRA, all test winters | day 0 (0–3 h) | day 1 (~24 h) | day 2 (~48 h) |
  |---|---|---|---|
  | Rule (wet-bulb) | 0.096 | −0.103 | −0.092 |
  | ICON snowfall with precipitation | 0.162 | 0.162 | 0.118 |
  | snow-pp-v1 (any hour in block) | 0.187 | 0.145 | 0.125 |
  | **snow-mos-v2** | **0.306** | **0.301** | **0.258** |

  - Per winter, MOS BSS (day 0 / 1 / 2): 2024/25 0.23 / 0.15 / 0.16; 2025/26 0.38 / 0.43 / 0.32; 2026/27 0.21 / 0.27 / 0.39 (only 7 event blocks).
  - Best-CSI thresholds: 0.25 / 0.30 / 0.20. At those thresholds POD is 0.33 / 0.37 / 0.44, FAR 0.25 / 0.32 / 0.41, CSI 0.30 / 0.32 / 0.34. The rule's CSI is 0.30 / 0.29 / 0.31, with FAR 0.34 / 0.51 / 0.50. The yes/no gain is small; the probability gain is large.
  - Uncertainty: 99 FRA event blocks across three winters. Differences under about 0.05 BSS are not reliable.
  - **Other models (run of 12 Dec 2026, snowfall with precipitation, yes/no):** each is scored on the blocks its Previous Runs archive covers, with the MOS on the same blocks. "Fair BSS" turns yes/no into the leave-one-winter-out event rate after yes and after no. CSI for the MOS uses its best threshold on those blocks.

    | Comparator (blocks, events) | lead | fair BSS model / MOS | CSI model / MOS |
    |---|---|---|---|
    | GFS, from Dec 2024 (1,656, 94) | day 0 / 1 / 2 | 0.26 / 0.31 · 0.23 / 0.31 · 0.12 / 0.26 | 0.37 / 0.29 · 0.36 / 0.33 · 0.29 / 0.35 |
    | ECMWF IFS, from 20 Nov 2025, day 0 only (873, 57) | day 0 | 0.24 / 0.36 | 0.41 / 0.38 |
    | Météo-France, all blocks (1,919, 99) | day 0 / 1 / 2 | 0.17 / 0.31 · 0.12 / 0.30 · 0.09 / 0.26 | 0.21 / 0.30 · 0.18 / 0.32 · 0.32 / 0.34 |
    | ICON snowfall, all blocks | day 0 / 1 / 2 | 0.19 / 0.31 · 0.14 / 0.30 · 0.14 / 0.26 | 0.24 / 0.30 · 0.27 / 0.32 · 0.25 / 0.34 |

  - Finding: the MOS wins every probability comparison. For yes/no detection GFS (day 0 and 1) and ECMWF (day 0) beat it. Next step, not yet tested: GFS and ECMWF snowfall as extra MOS features (their shorter archives limit training).
- **Command:** `python -m fra_forecast.snow_mos --data-dir data` writes `fra_forecast/models/snow-mos-v2.json` and `snow-mos-v2-evaluation.json`. This container cannot reach the API. v2 beat snow-pp-v1 at every lead, so both JSON files are committed.
- **Once the JSON exists:**
  - `hours[].ml.p_winter_6h` and `model_6h` are set.
  - Top-level `ml.window_model` names the model and its best thresholds.
  - `/api/winter-model-mos` serves the evaluation.
  - `hours[].ml.p_winter_precip` stays snow-pp-v1.
- **Lead times are approximate:** day 0 ≈ 0–3 h, day 1 ≈ 24–27 h, day 2 ≈ 48–51 h. Run publication delays are not checked.

## Forecast-trained model `snow-mos-v3` (12 Dec 2026, trained, committed, live on this branch)

`fra_forecast/snow_mos_v3.py` builds the round-1 experiment variant `both`. That variant beat snow-mos-v2 at FRA on Brier skill and best-threshold CSI at every lead (see the experiments below).
- **Inputs:** snow-mos-v2's ICON block features, plus:
  - the ICON weather code: the share of snow, freezing and liquid codes in the block;
  - ICON mean cloud cover;
  - GFS (`gfs_seamless`) and ECMWF IFS (`ecmwf_ifs025`) at the same point: snowfall yes/no, log precipitation sum and minimum 2 m temperature, each with an availability flag;
  - the share of models that forecast snow.
- **Logistic regression** fitted on 25 DWD stations and scored at FRA by leaving one winter out. The scores are pooled in the same format as v2.
- **ECMWF and lead time:** the ECMWF archive has the newest run only, so the model learned ECMWF at the shortest lead only. Live, ECMWF is used only for windows starting within 12 h (`ECMWF_MAX_LEAD_H`); later windows get the ECMWF flag 0, as in training. Missing GFS or ECMWF input is a 0 flag, never a filled-in value.
- **Train and export:** `python -m fra_forecast.snow_mos_v3 --data-dir data` writes these files to `fra_forecast/models/`:
  - `snow-mos-v3.json`: the coefficients;
  - `snow-mos-v3-evaluation.json`;
  - `snow-mos-v3-blocks.json`: every FRA test block.

  The run reuses the cached Previous Runs months from the experiments, plus Météo-France at FRA, which was cached by the v2 run.
- **Live:** `refresh_winter` also fetches GFS and ECMWF from `api.open-meteo.com` (`forecast_other_models`, 56 h). `winter.build` uses snow-mos-v3 when `snow-mos-v3.json` exists, otherwise snow-mos-v2. If the GFS or ECMWF request fails, v3 still runs, with those flags at 0. This is recorded in `ml.window_model.other_models_available`.
- **Tested here:** the unit tests include a check that the same forecast hours give the same feature vector in training and live. A synthetic dry run of the build passed. The live GFS/ECMWF request could not be tested in this environment (Open-Meteo returned 429); its parser is tested with a fixture.
- **Training run on 12 Dec 2026:** the trained model reproduces the experiment's `both` variant exactly.
  - Scores at FRA, leave one winter out, BSS for day 0 / 1 / 2:

    | | BSS | Best-threshold CSI |
    |---|---|---|
    | snow-mos-v3 | 0.415 / 0.399 / 0.341 | 0.509 / 0.419 / 0.371 (thresholds 0.20 / 0.25 / 0.25) |
    | snow-mos-v2 | 0.306 / 0.301 / 0.258 | 0.300 / 0.319 / 0.341 |

  - BSS per winter:

    | Winter | BSS day 0 / 1 / 2 |
    |---|---|
    | 2024/25 | 0.366 / 0.203 / 0.213 |
    | 2025/26 | 0.460 / 0.573 / 0.436 |
    | 2026/27 (7 events) | 0.385 / 0.343 / 0.439 |

  - On the comparators' own blocks, v3 now also beats their yes/no on CSI. GFS and ECMWF are also inputs to v3.

    | Day | Model compared | Blocks | v3 CSI | Model's CSI |
    |---|---|---|---|---|
    | 0 | ECMWF | 873 | 0.556 | 0.409 |
    | 0 | GFS | 1656 | 0.520 | 0.371 |
    | 1 | GFS | — | 0.431 | 0.360 |
    | 2 | GFS | — | 0.369 | 0.288 |

- **Paired bootstrap of v3 against v2:** the same FRA test blocks (5,757), with whole ISO weeks resampled (71 weeks, 2,000 draws). Gains are v3 minus v2, with 90 % intervals:

  | Day | BSS gain | CSI gain at best thresholds |
  |---|---|---|
  | 0 | +0.109 [0.062, 0.163] | +0.209 [0.123, 0.283] |
  | 1 | +0.098 [0.051, 0.150] | +0.100 [0.059, 0.145] |
  | 2 | +0.083 [0.034, 0.136] | +0.030 [−0.037, 0.092] |

  - The probability gain is clear at every lead.
  - The yes/no gain is clear at days 0–1 but not resolved at day 2.
  - Thresholds are picked on the same test blocks for both models.
- **Checked here after Philipp pushed the trained files (8bb3df6):**
  - `snow-mos-v3.json` loads, and its feature list matches the code.
  - With these coefficients, `winter.build` sets `model_6h` to `snow-mos-v3` and gives plausible values: about 0.99 for cold, wet weather with GFS/ECMWF snow, 0.97 without the other models, 0.0001 for mild rain and 0.04–0.06 for cold, dry weather.
  - All tests pass.
- **Caveat:** v3 was chosen as the best of six variants on the same test winters, so the gain on new winters is likely a little smaller. Bootstrap intervals come from `snow-mos-v3-blocks.json`.

## Training experiments for the 6-hour model (12 Dec 2026, run on Philipp's Mac)

`python -m fra_forecast.snow_mos_exp --data-dir data` compares six variants with the same leave-one-winter-out test at FRA and writes `fra_forecast/models/snow-mos-experiments.json`. The live model is not changed.
- `v2`: today's features. This reproduces snow-mos-v2.
- `icon_extra`: adds ICON weather code, freezing level, cloud cover and 0 cm soil temperature. Each field is probed first and dropped if the archive does not serve it.
- `multi_model`: adds GFS (archive from Dec 2024) and ECMWF IFS (from Nov 2025, newest run only) at every station: snowfall yes/no, precipitation sum and minimum temperature, plus an availability flag. Missing inputs become 0 with flag 0.
- `both`: both additions. `both_hgb`: the same inputs with gradient boosting.
- `v2_fra_only`: today's features trained on FRA alone, to test whether the other 24 stations help.

A variant replaces snow-mos-v2 only if it beats it at FRA on both Brier skill and best-threshold CSI. A variant that uses GFS or ECMWF also needs those models in the live forecast.
If Open-Meteo's rate limit stops the run, loaded months stay cached: start the same command again later.

### Result of the run on 12 Dec 2026

- The ICON archive serves `weather_code` and `cloud_cover`; `freezing_level_height` and `soil_temperature_0cm` are not available and were dropped.
- Training data: 174,051 blocks at 25 stations, 8,403 of them with winter precipitation. FRA has 2,334 blocks, 1,712 with GFS and 929 with ECMWF.
- Scored at FRA with leave-one-winter-out. CSI, POD and FAR are taken at each variant's best-CSI threshold, which is shown after `@`.

| Variant | Day 0 BSS / CSI / POD / FAR | Day 1 BSS / CSI / POD / FAR | Day 2 BSS / CSI / POD / FAR | Worst-winter BSS |
|---|---|---|---|---|
| v2 | 0.306 / 0.300 / 0.33 / 0.25 @0.25 | 0.301 / 0.319 / 0.37 / 0.32 @0.30 | 0.258 / 0.341 / 0.44 / 0.41 @0.20 | 0.149 |
| icon_extra | 0.402 / 0.411 / 0.47 / 0.22 @0.30 | 0.363 / 0.373 / 0.41 / 0.21 @0.40 | 0.300 / 0.361 / 0.66 / 0.56 @0.15 | 0.209 |
| multi_model | 0.348 / 0.427 / 0.47 / 0.19 @0.15 | 0.357 / 0.397 / 0.47 / 0.27 @0.20 | 0.317 / 0.353 / 0.56 / 0.51 @0.10 | 0.146 |
| **both** | **0.415 / 0.509 / 0.56 / 0.14 @0.20** | **0.399 / 0.419 / 0.49 / 0.27 @0.25** | **0.341 / 0.371 / 0.43 / 0.28 @0.25** | 0.203 |
| both_hgb | 0.480 / 0.528 / 0.66 / 0.27 @0.15 | 0.383 / 0.406 / 0.53 / 0.36 @0.20 | 0.312 / 0.346 / 0.47 / 0.42 @0.20 | 0.154 |
| v2_fra_only | 0.298 / 0.292 / 0.33 / 0.30 @0.25 | 0.273 / 0.295 / 0.33 / 0.28 @0.40 | 0.240 / 0.309 / 0.38 / 0.39 @0.20 | 0.114 |

**Strongest inputs of `both`** (standardised logistic coefficients):

| Input | Coefficient |
|---|---|
| `logit_pp_any` | +4.69 |
| `wet_fraction` | −1.11 |
| `gfs_t_min` | −1.07 |
| `log_p_sum` | −0.83 |
| `cloud_cover_mean` | +0.81 |
| `tw_min` | +0.79 |
| `wc_liquid_fraction` | +0.58 |
| `wc_snow_fraction` | +0.49 |

The inputs are correlated, so the sign of a single coefficient should not be over-read.

**Reading:**
- `both` (logistic) beats v2 on BSS and best-threshold CSI at every lead, which meets the replacement rule. Its worst winter also improves from 0.149 to 0.203.
- `both_hgb` is best at day 0 only and varies more between winters.
- Training on FRA alone is worse at every lead, so the 24 other stations help.

**Caveats:**
- The best of six variants carries some selection luck.
- Thresholds are picked on the test predictions, as they are for every variant.
- ECMWF is archived only from Nov 2025 and only for the newest run (day 0). At days 1–2 the model therefore runs with the ECMWF flag at 0, and live use must keep it that way unless the model is retrained.
- Bootstrap intervals are still to come; they need `snow-mos-experiments-blocks.json` from the next run.

**Status (updated):** built as `snow_mos_v3.py`, see above; it goes live once `snow-mos-v3.json` is trained and committed. Previously: a candidate snow-mos-v3, not implemented live. Going live needs live GFS and ECMWF fetches in the forecast path and a v3 model export. The live model is still snow-mos-v2.

### Round 2: what makes snow-mos-v3 better (run on 12 Dec 2026)

`python -m fra_forecast.snow_mos_exp --data-dir data --round 2` writes `snow-mos-experiments-2.json` and `-2-blocks.json`. It uses the same leave-one-winter-out test at FRA as round 1.
- `v3`: snow-mos-v3 as trained (the reference).
- `v3_t850`: adds the ICON 850 hPa minimum temperature, if the Previous Runs archive serves it (probed first; a new fetch per station).
- `v3_obs`: adds persistence, i.e. whether winter precipitation was reported in the hour that ends at the block start. Newest run only; that hour is over before the block, like the last METAR before a live window. Going live would need the latest station or METAR observation as an input.
- `v3_t850_obs`: both additions.
- `v3_c03`: stronger regularisation (C = 0.3).
- `v3_avg`: the mean of logistic regression and gradient boosting.

Result:
- The archive does not serve ICON `temperature_850hPa`: the request returned HTTP 400, so `v3_t850` and `v3_t850_obs` were skipped.

| Variant | Day 0 BSS / CSI | Day 1 BSS / CSI | Day 2 BSS / CSI | Worst-winter BSS |
|---|---|---|---|---|
| v3 | 0.415 / 0.509 | 0.399 / 0.419 | 0.341 / 0.371 | 0.203 |
| v3_obs | **0.504 / 0.565** | 0.399 / 0.414 | 0.344 / 0.366 | 0.206 |
| v3_c03 | 0.420 / 0.495 | 0.401 / 0.415 | 0.342 / 0.369 | 0.203 |
| v3_avg | 0.458 / 0.546 | 0.401 / 0.431 | 0.333 / 0.365 | 0.187 |

Reading:
- Persistence helps only at the shortest lead, where it carries information: day-0 BSS rises from 0.42 to 0.50.
- Days 1–2 stay within noise, as expected, because the feature is 0 there.
- It does not help the 8-h order decision.
- Using it live needs an observation that matches the training label (DWD 01420 hourly present weather). The live 10-min station data or the METAR differ from that label source; this is not implemented.
- Regularisation and the logistic/boosting average bring no consistent gain. The average is worse at day 2 and in the worst winter.

The same rule applies: a variant replaces snow-mos-v3 only if it beats v3 on BSS and CSI at every lead, and only by a margin that is not just the luck of picking the best of six.

## Archive probe and 6–12 h lead training (12 Dec 2026, code ready, run pending)

Why: snow-mos-v3 learned only from the newest run (≈0–3 h) and the runs 1 and 2 days earlier (≈24 h, ≈48 h). The winter service is ordered about 8 h ahead, and that lead is not measured yet.

1. `python -m fra_forecast.archive_probe --data-dir data` checks how far back Open-Meteo's archives go at FRA.
   - Archives: Single Runs (`icon_d2`, `icon_eu`, `ecmwf_ifs025`, `gfs_global`), Historical Forecast and Previous Runs.
   - It binary-searches for the first day with data and spot-checks 15 Dec and 15 Jan of each winter for gaps.
   - For single runs it also reports the run hours, the forecast length, the variables served and whether several stations fit in one request.
   - It writes `data/archive-probe.json`, including an estimate of how many requests the lead training needs. Roughly 100–200 requests in total.
   - This environment could not run it: Open-Meteo returned 429, and the Historical Forecast host is not allowed here.
2. `python -m fra_forecast.snow_mos_lead --data-dir data [--stations 10] [--no-other-models]` builds training rows from single ICON runs.
   - **Runs and blocks:** ICON runs at 00/06/12/18 UTC in the cold months, all stations in one request per run. The blocks start 6, 12 and 18 h after the run.
   - **Issue time:** run time + 2 h for ICON-D2 or + 3 h for ICON-EU. The blocks therefore start about 4, 10 and 16 h after issue.
   - **GFS and ECMWF:** taken from the latest run that was usable at the issue time (assumed delays: GFS 5 h, ECMWF 7 h). ECMWF is used only within 12 h, as live.
   - **Features:** v3's own code path. A unit test checks that a single-run row and the live path give the same vector.
   - **Test:** leave one winter out at FRA.
     - `v3`: today's model, scored at the new leads.
     - `v3_lead`: v3 plus the single-run rows of the other winters.
     - Both are scored on the same blocks, next to ICON snowfall yes/no and the rule baseline.
     - The run also reports whether `v3_lead` changes v3's skill at 0–3 h, 24 h and 48 h.
   - **Output:** `fra_forecast/models/snow-mos-lead-evaluation.json` and `-blocks.json`. The live model is not changed.
   - **Request budget:** this needs many runs. It reads the model and first day from the probe file, and fetched runs are cached. A run stopped by the rate limit resumes with the same command. `--stations 10` reduces the calls.
   - Publication delays are assumed, not logged; the evaluation records them.

### First results (Philipp's Mac, 13 Dec 2026)

**Archive probe.** At FRA, each archive reaches back to:

| Archive | Model | First day |
|---|---|---|
| Single Runs | ICON-D2, ICON-EU, ECMWF, GFS | **2026-04-02** |
| Historical Forecast | ICON | 2022-11-13 (spot-check gap 2024-01-15 for ICON-D2) |
| Historical Forecast | GFS | 2021-03-23 |
| Historical Forecast | ECMWF | 2024-02-03 |
| Previous Runs (what v3 uses) | ICON | 2024-01-19 |
| Previous Runs | GFS | 2021-03-24 (spot-check gap 2024-01-15) |
| Previous Runs | ECMWF | 2024-02-04 |

The Single Runs archive serves all run hours (ICON 00–21 UTC every 3 h, GFS and ECMWF every 6 h). It serves every variable v3 needs, and several stations fit in one request.

**Lead training** (`--stations 10`, 400 ICON-D2 runs, 11,787 rows, 237 with winter precipitation). Only one winter could be tested: 2026/27 up to 10 Dec, with 7 FRA events per lead.

| Lead after issue | v3 BSS | CSI | POD | FAR | ICON yes/no CSI | Rule CSI |
|---|---|---|---|---|---|---|
| ≈4 h | 0.43 | 0.50 | 0.71 | 0.38 | 0.29 | 0.44 |
| ≈10 h | 0.38 | 0.60 | 0.86 | 0.33 | 0.29 | 0.40 |
| ≈16 h | 0.58 | 0.63 | 0.71 | 0.17 | 0.29 | 0.30 |

- `v3_lead` gives the same numbers as v3. The single-run rows of the other winters are only April 2026 (Single Runs start 2026-04-02), far too few to change the fit.
- The winter 2025/26 fold showed a BSS of 1.0 at 0 events. That value says nothing: the skill is now reported as null when a test set has no events.
- **Reading:** v3 shows no collapse at the 8-h ordering lead, but 7 events cannot measure skill. The live model stays unchanged.
- **Next:** the Single Runs archive adds runs every winter, so this check grows by itself. The Historical Forecast API (ICON from Nov 2022) could add 2022/23 and 2023/24 at short lead. It is not reachable from the cloud container.

## Round 3: fewer false alarms (13 Dec 2026, run on Philipp's Mac)

Goal agreed with Philipp on 13 Dec 2026: lower the false-alarm rate.

**Finding that motivates it.** Most of v3's false alarms are timing errors. In `snow-mos-v3-blocks.json`, at the best-CSI threshold:
- At 1 day ahead, 13 of 18 false alarms had snow in the neighbouring 6-h block, and 16 within ±12 h.
- Per calendar day (UTC), the false-alarm rate is 12 % instead of 27 % per block (1 day ahead), and 6 % instead of 14 % at the newest run.

**Script.** `python -m fra_forecast.snow_mos_r3 --data-dir data [--stations N] [--no-history]` scores these variants against v3 on the same FRA test blocks (leave one winter out):

| Variant | What it adds |
|---|---|
| `v3` | nothing: reproduces snow-mos-v3 |
| `v3_timing` | timing inputs (see below) |
| `v3_hist` | training rows from two more winters (see below) |
| `v3_timing_hist` | both |
| `v3_all` | both plus persistence (winter precipitation observed in the hour before the block) |

**Timing inputs (9 features).**
- How the block's ICON precipitation is spread over its 6 hours: first-half share, share in the edge hours, position of the peak hour.
- The ICON forecast for the block before it, at the same lead: pp logit, precipitation sum, wet fraction, minimum wet-bulb temperature, with an availability flag.
- The block before uses runs no newer than the block's own. The block after is deliberately left out: at the newest lead its hours come from runs issued after the block's forecast, which would leak. A test checks this.

**More training rows.**
- Winters 2022/23 and 2023/24 come from the Historical Forecast API: ICON from 2022-11-13 and GFS, newest run only, cold months until Jan 2024.
- From Feb 2024 the Previous Runs archive is used, as before.
- DWD labels at all stations are loaded from Oct 2022.
- FRA's Feb 2024 overlap checks that both archives agree: mean temperature difference and wet-hour agreement.
- The history winters also serve as two extra FRA test winters at the newest lead, reported apart.

**Metrics.** Besides BSS and best-CSI, each variant reports, at v3's detection rate per lead:
- false alarms;
- how many of them had snow within ±6 h;
- false-alarm days.

**Output.** `fra_forecast/models/snow-mos-experiments-3.json` and `-blocks.json`. The live model does not change.

**Live use.** If the timing inputs are adopted, the live refresh must also request the 6 hours before the first window (Open-Meteo `past_hours`). Without them, the first window's "block before" flag is 0.

**Results (Philipp's Mac, 13 Dec 2026, 25 stations).**
- 202,811 training blocks, 10,871 of them with winter precipitation; 28,760 come from the history winters.
- The history check at FRA, Feb 2024 (672 hours), gave a mean temperature difference of 0.0 °C and wet-hour agreement of 1.0. Both archives therefore serve the same newest-run values. The history adds day-0 rows only.

Best-CSI threshold per lead (test winters 2024–2026 at FRA):

| Variant | day 0 BSS / CSI / POD / FAR | day 1 BSS / CSI / POD / FAR | day 2 BSS / CSI / POD / FAR |
|---|---|---|---|
| v3 | .415 / .509 / .56 / .14 | .399 / .419 / .49 / .27 | .341 / .371 / .43 / .28 |
| v3_timing | .433 / .496 / .57 / .20 | .411 / .410 / .51 / .32 | .348 / .393 / .47 / .28 |
| v3_hist | .431 / .508 / .63 / .27 | .400 / .412 / .49 / .29 | .340 / .364 / .43 / .31 |
| v3_timing_hist | .443 / .520 / .65 / .27 | .409 / .410 / .51 / .32 | .347 / .390 / .47 / .29 |
| v3_all | .510 / .558 / .64 / .18 | .405 / .405 / .47 / .27 | .348 / .381 / .46 / .30 |

The best-CSI threshold picks a different detection rate per variant, so its FAR cannot be compared directly. The like-for-like comparison holds detection at v3's level.

False alarms at v3's detection rate (false blocks / alarm blocks; false days / alarm days). These counts were recomputed from the stored blocks after a fix: the first run compared detection with the rounded target (0.495 instead of 49/99), so v3 was matched one threshold step lower at days 0 and 1. The run's printout and the first version of this section said 31 → 22 false alarms at day 1. That came from this error.

| Variant | day 0 (POD .556) | day 1 (POD .495) | day 2 (POD .434) |
|---|---|---|---|
| v3 | 9/64; 3/37 | 18/67; 4/34 | 17/60; 4/31 |
| v3_timing | 12/67; 2/38 | 22/72; 6/36 | 15/59; 2/28 |
| v3_hist | 13/69; 4/41 | 20/69; 6/37 | 19/62; 6/33 |
| v3_timing_hist | 13/70; 2/40 | 23/72; 6/36 | 14/57; 2/28 |
| v3_all | 8/63; 2/38 | 22/71; 5/35 | 16/60; 3/29 |

Extra test winters (newest run, best-CSI threshold):

| Variant | 2022/23 (40 events) BSS / CSI / FAR | 2023/24 (30 events) BSS / CSI / FAR |
|---|---|---|
| v3_hist | .454 / .449 / .29 | .611 / .521 / .42 |
| v3_timing_hist | .465 / .478 / .21 | .596 / .543 / .39 |
| v3_all | .573 / .638 / .19 | .626 / .562 / .40 |

**Significance check.** `python -m fra_forecast.snow_mos_r3_check --reps 1000 --pods 0.6 0.65` writes `fra_forecast/models/snow-mos-experiments-3-check.json`.
- It is a paired bootstrap over calendar weeks within each test winter: 71 weeks and 99 snow blocks per lead. Weeks are used because snowy spells span days. Resampling by day gives nearly the same intervals.
- The matching threshold is chosen again in every resample.
- It is run at v3's best-CSI detection rate and at 60 % and 65 %.

| Lead | Variant | False alarms vs v3 (95 % interval) at v3's rate / 60 % / 65 % | Brier vs v3: share of resamples better |
|---|---|---|---|
| day 0 | v3_timing | +3 [−24, 10] / −9 [−28, 9] / −4 [−33, 10] | 99 % |
| day 0 | v3_timing_hist | +4 [−29, 8] / −5 [−34, 7] / −11 [−41, 7] | 100 % |
| day 0 | v3_all | −1 [−39, 3] / −13 [−51, 4] / −20 [−63, 2] | 100 % |
| day 1 | v3_timing | +4 [−27, 12] / −9 [−34, 10] / −7 [−35, 9] | 94 % |
| day 1 | v3_timing_hist | +5 [−27, 11] / −3 [−33, 12] / −1 [−34, 14] | 90 % |
| day 2 | v3_timing | −2 [−32, 6] / −10 [−29, 21] / +8 [−25, 22] | 72 % |
| day 2 | v3_timing_hist | −3 [−33, 11] / +3 [−30, 22] / +11 [−29, 21] | 69 % |

**Reading (corrected).**
- **No variant lowers false alarms reliably.** Every interval includes 0.
  - At v3's own detection rate, the timing variants give about as many false alarms as v3.
  - At higher detection (60–65 %), timing and observed persistence tend to give fewer, but not reliably.
- **The false-alarm count is very jumpy.** At day 1, v3 needs 18 false alarms for 49 snow blocks and 31 for 50. One snow block more costs 13 false alarms. With about 100 snow blocks per lead, differences of 5–10 false alarms cannot be told apart from chance.
- **What holds is a better probability at the newest run (day 0).**
  - The Brier score is better in 98–100 % of resamples for all variants.
  - It is better by far with observed persistence: v3_all BSS .510 vs .415.
  - At days 1–2 the gain is small and uncertain: Brier better in 69–94 % of resamples.
- **Consequence for the goal "fewer false alarms":**
  - More of the same forecast inputs does not get there.
  - Options are a cost-based threshold (FraAlliance's cost of a missed vs an unneeded order) and day-level alarms instead of 6-h blocks; false-alarm days are already far fewer.
  - Ensembles or more test winters are other options.

**Candidate (not adopted).** Observed persistence for the first window (v3_all at day 0) is the only clear gain. It needs the latest DWD observation in the live refresh. Timing inputs are not worth `past_hours` on this evidence.

**Canvas.** The Design canvas page "Winterdienst · 48-h-Prognose" has a draft chart "Wann genau? Schnee je 6-Stunden-Fenster". It shows a per-day probability band over per-window bars, with the warning threshold and the ordering limit. It uses sample data and is not in the app yet.

## Snow log, check against observations and today's correction (13 Dec 2026, implemented, correction model trained)

Requested by Philipp on 13 Dec 2026: forecast snow for today, then compare with what happened and correct when observations come in. Online re-learning of the model over days was replayed on the winters 2024–2026 first, with the wind model's safeguards (shrinkage to the raw forecast, each window once, decay, guard). Probabilities improved slightly (Brier 0.0276 → 0.0262–0.0270 at the newest run). False alarms did not fall in any setting and mostly rose. It was therefore not built. What helps is the observation of the hour before a window (rounds 2 and 3), so that is the correction.

**Protocol** (`fra_forecast/snow_log.py`).
- Every refresh appends `data/winter/snow-log.jsonl`. Each line holds `issued_at`, the 6-h model, its thresholds and the correction status, plus `windows[]` with `first_hour`, `lead_h`, `p` (snow-mos-v3) and `p_corrected` (first window only).
- Only the first refresh of each issue hour is kept, as in `winter_eval`. The log is append-only.

**Check against observations.**
- A window is labelled once it is over.
- Provisional label: EDDF METAR, within minutes. It counts snow, sleet, graupel, ice pellets, freezing drizzle or rain, but not freezing fog.
- Final label: DWD 01420 hourly present weather. This is the training label; DWD publishes it about a day later (on 13 Dec 2026 at 12 UTC, the last hour was 12 Dec 00 UTC). It is fetched at most every 3 h and replaces the provisional label.
- Labels use the training rule: any winter hour makes 1, and at least 4 dry labelled hours make 0. Missing reports leave the window unlabelled.
- Output: `data/winter-snow-verification.json`, `/api/winter-snow-verification`, schema `winter-snow-verification-0.1`. The same `today_utc`, `scores` and `log` are in `winter.json` as `snow_verification`.
  - `today_utc[]`: the four UTC blocks of the day, each with `state` (`ahead`, `running`, `over`, `over_unlabelled`), `observed`, `label_source` and `forecasts.order` / `forecasts.latest`.
    - `order` is the latest forecast issued at least 8 h before the block.
    - `latest` is the last forecast before the block's first hour ended. It is the one that can use the observation, so it may be issued up to 1 h into the block, as the newest run in training.
    - Each forecast has `p`, `p_v3`, `threshold`, `alarm`, `corrected` and `outcome` (`hit`, `miss`, `false_alarm`, `correct_no`).
  - `scores`: Brier, hits, misses, false alarms, POD and FAR over finished UTC blocks. They are given for the order lead, the latest forecast, and the latest without correction (the live comparison of v3 and the correction). A warning appears below 10 snow windows.

**Today's correction** (`fra_forecast/snow_obs.py`, model `snow-mos-v3-obs`).
- Inputs: snow-mos-v3's inputs plus winter precipitation in the hour before the window, with an availability flag.
- Training: same rows and folds as v3; the observation is DWD 01420 present weather of the hour ending at the block start, newest run only.
- Live, the input is the EDDF METAR of that hour, because the DWD label is a day late. This is a documented train/serve difference: the airport is 4 km from 01420, and METAR and SYNOP observers differ.
- Only the first window of each refresh is corrected, the one starting now. Later windows keep v3. With hourly refreshes, today's forecast is corrected hour by hour.
- `winter.json`:
  - `hours[0].ml.p_winter_6h_corrected`;
  - `ml.window_model.correction` with `status` (`applied`, `no_model_artifact`, `no_observation`, `no_inputs`), `observation` (hour, value, METAR times) and `best_threshold`.
  - `p_winter_6h` is unchanged.
- **Trained on 13 Dec 2026** on Philipp's machine with `python -m fra_forecast.snow_obs --data-dir data` (artifacts `fra_forecast/models/snow-mos-v3-obs.json` and `-evaluation.json`). Leave one winter out at FRA, newest run, 1919 blocks (1916 with an observation), scored on the same blocks as v3:

  | Model | Brier | BSS | Threshold | CSI | POD | FAR |
  |---|---|---|---|---|---|---|
  | snow-mos-v3-obs (with observation) | 0.02346 | 0.504 | 0.20 | 0.565 | 0.616 | 0.129 |
  | snow-mos-v3 | 0.02765 | 0.415 | 0.20 | 0.509 | 0.556 | 0.141 |

  Better on every measure, at the same threshold. This is day 0 only, and the training observation is DWD 01420, not the METAR used live, so the live scores in `snow_verification` are the check that counts. No significance test was run for this comparison; round 3's week bootstrap found the Brier gain of the observation reliable at day 0.

**Limits.**
- On Vercel the log is per-instance storage and starts empty after a cold start. A persistent server or a local run keeps it; durable storage (a database) is open.
- Labels are observed weather, not Fraport service orders.

**Checked here.**
- 8 tests in `tests/test_snow_log.py`: observation hour, freezing fog, protocol dedupe, DWD-over-METAR label, DWD zip parsing, today's view with order and latest forecasts, live correction only for the first window.
- A live refresh into a scratch folder: METAR labels for today's finished blocks, DWD cached, status `no_model_artifact`.
- A synthetic dry run of the training: 26 inputs, the 24 of v3 plus 2.

## Not implemented / open

- **Probabilities stay `null`.** An ensemble (for example ICON-D2-EPS from `ensemble-api.open-meteo.com`, which this environment's network does not allow) would give member fractions. A calibrated probability also needs labels.
- **No trained model.** It needs Fraport winter-service records with time, level and area as labels. Without them no accuracy can be reported. METAR SN/FZRA can serve as a proxy for snowfall, not for service orders.
- **Precipitation type of radar cells:** each cell uses the airport's wet-bulb forecast, not a per-cell type. DWD's hydrometeor classification could replace this.
- **Evaluation has no scores yet:** on 11 Dec 2026 there were 400 METARs, 200 labelled hours and 7 winter-weather hours, but 0 matched forecasts, because the log only starts now. On Vercel the file system is ephemeral, so the log does not persist there. A persistent host or the backfill CLI is needed.
- **Regional field** in this environment: Open-Meteo returned 429, so the UI was checked with a synthetic local fixture only.
- **Not checked with live data:** on 11 Dec 2026 Open-Meteo returned 429 (daily limit) for this environment. The snow-forecast parser is tested with fixtures. The live DWD radar was parsed successfully (about 51–61 cells, motion towards SE at about 60 km/h).
