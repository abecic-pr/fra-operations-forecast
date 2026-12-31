# Application and model data

Recommended data contract, 30 October 2026. Scope: Frankfurt/EDDF, operating direction 07/25, meteorological usability of RWY18 and an hourly forecast up to 48 h. Sources and verified links are in `data-sources.md`.

The requirements are extracted from the user's PDF `AI_Week_2026_Hackathon_-_FraAlliance_Case.pdf`, page 1, sections 1–4. The additional fields below are implementation recommendations, not additional requirements from the organisers.

## Data the person monitoring the application must be able to obtain

| Data | Recommended field | Content / unit | Priority |
|---|---|---|---|
| Airport and time zone | `airport_icao`, `display_timezone` | EDDF, Europe/Berlin | P0 |
| Current observed operating direction | `observed_operating_direction` | `07`, `25` or `unknown`; never a weather forecast presented as an observation | P0 |
| Since when the current direction applies | `operating_direction_since` | Timestamp, or null if not known | P0 |
| Source and check time of the direction | `operating_direction_source`, `operating_direction_observed_at` | DFS/UNH, Fraport or derived from flights, with a confidence label | P0 |
| Mean wind speed | `wind_speed_kt` | Knots; with the averaging period | P0 |
| Direction the wind blows from | `wind_from_deg_true` | 0–360° relative to true north; null for unknown/variable direction | P0 |
| Direction variability | `wind_variable`, `wind_sector_from_deg`, `wind_sector_to_deg` | Keep VRB and the range from the raw METAR | P0 |
| Wind gusts | `wind_gust_kt`, `gust_from_deg_true` | Maximum and its direction when known; null is not 0 | P0 |
| Headwind/tailwind component for 07, 25 and 18 | `runway_wind[].headwind_kt`, `tailwind_kt` | Calculated from direction, speed and runway orientation | P0 |
| Crosswind component and gust component | `runway_wind[].crosswind_kt`, `gust_crosswind_kt` | Separately for each direction, flagged as an approximation if the gust direction is not known | P0 |
| Margin to thresholds | `tailwind_margin_kt`, `crosswind_margin_kt` | A positive value means remaining margin; boundary conditions according to the rules below | P0 |
| Estimate of current meteorological usability of 18 | `rwy18_weather_state` | `usable`, `not_usable`, `uncertain`, `unknown` | P0 |
| Confirmed operational status of 18 | `rwy18_operational_status` | `open`, `closed`, `restricted`, `unknown`; only with an appropriate source | P0 |
| Forecast direction for each future hour | `forecast[].operating_direction` | `07`, `25` or `unknown` | P0 |
| Direction probabilities | `forecast[].p_od07`, `p_od25` | Number 0–1; sum to 1 when the classification is available | P0 |
| Probability of usability of 18 | `forecast[].p_rwy18_weather_usable` | Number 0–1; clearly refers to weather conditions | P0 |
| Hourly wind and gust forecast | `forecast[].wind_speed_kt`, `wind_from_deg_true`, `wind_gust_kt` | Same units and definitions as the observations | P0 |
| Next expected direction change | `next_od_change` | From/to which direction, time or time window, probability and status | P0 |
| Next expected change in usability of 18 | `next_rwy18_change` | Deterioration/improvement, time window and probability | P0 |
| Reason for the estimate or warning | `reason_codes`, `reason_text` | E.g. tailwind, crosswind gusts, duration of unfavourable wind, model disagreement | P0 |
| Data age and quality | `data_age_seconds`, `quality_status` | Fresh, stale, incomplete, no data; per source | P0 |
| Issue time and horizon | `forecast_issued_at`, `valid_time`, `lead_time_hours` | Do not mix up the generation time and the time the forecast applies to | P0 |
| Additional meteorological context | `visibility_m`, `ceiling_ft_agl`, `weather_codes`, `temperature_c`, `dew_point_c`, `qnh_hpa` | Visibility, base of the lowest BKN/OVC layer or vertical visibility, phenomena, temperature, dew point, pressure | P1 |
| Warnings and non-weather reasons | `weather_alerts`, `operational_restrictions` | SIGMET/CAP/NOTAM with area and validity interval | P1 |
| Model quality on the test | `model_metrics_by_horizon` | Results for 1, 6, 24 h, test period and number of samples/events | P0 for evaluation |

P0 = first version; P1 = useful addition after the basic flow. A field can be mandatory in the contract and still be `null`/`unknown` when the source is not available. That is more accurate than inventing values.

`next_*_change` should have the status `change_expected`, `no_change_within_horizon` or `unknown`. A null time without a status is not sufficient. An hourly forecast does not justify apparent minute-level precision for a change; an interval is more appropriate. The probability of an event within an interval is not the same as the probability of one class in one hour.

## Input data to store for the model

| Dataset | Minimum fields | Why |
|---|---|---|
| Wind observations | Time, speed, direction, gust, gust direction, measurement interval, quality flags | Main predictors and component calculation |
| Recent history | Last 10/30/60/180 min, u/v components, variability, maxima, change in direction/speed | Distinguishes a passing gust from a persistent change |
| Current operations | Observed OD, time of last change, status of 18 if known, data age | Persistence and the model's initial state |
| Forecast runs | Model, run, availability time, valid time, horizon, wind/gusts | Future conditions without using information that did not yet exist |
| Additional meteorology | Temperature, dew point, pressure and its change, visibility, clouds, precipitation | Test whether it improves prediction |
| Spatial/vertical context | Nearby stations, forecast grid-cell coordinate, wind above ground | Possible arrival of a change from the direction of the Taunus |
| Outcomes for learning | Actual OD over time, OD changes, actual runway of a flight, status of 18 and reason, label source | For training and independent evaluation |
| Provenance of each record | URL/product, station identifier, download time, raw record, parser version | Reproducibility and distinguishing sources |

Proposed initial feature set: `u10`, `v10`, gust, tailwind and crosswind component for 07/25/18, current OD, duration of the current OD, tailwind duration, wind trend over 30/60 min, and forecast u/v and gusts for the target hour. Add temperature/pressure/upper-level wind only after comparing results. Seasonal and hour-of-day indicators can be useful, but do not on their own replace meteorological inputs.

Wind from DWD, Bright Sky and Meteostat can come from the same station. Do not count such copies as three independent measurements.

## Challenge rules and derived data

For the baseline, use the orientations from the PDF: 07 = 70°T, 25 = 250°T, 18 = 180°T. For the actual geometry, store verified orientations from the AIP or metadata separately; do not mix magnetic runway designators with true north.

For speed `V`, the direction the wind blows from `theta` and runway orientation `psi`:

```text
delta = theta - psi                    # trigonometry uses radians
headwind = V * cos(delta)              # positive: headwind
tailwind = max(0, -headwind)
crosswind = abs(V * sin(delta))
```

If the gust direction is known, calculate the gust components from it. If not, using the mean direction with the gust speed is an approximation and must be flagged. Do not combine mismatched maxima and directions from different intervals as if they were the same event. For VRB or a wide direction range, a range of components can be shown instead of a single falsely precise value.

| Rule from the PDF | Data that must exist |
|---|---|
| Tailwind for landing must be < 10 kt; at ≥ 10 kt an OD change follows | Tailwind component on the currently active direction |
| Tailwind for take-off must be < 15 kt | Component for the selected departure runway |
| On RWY18, a tailwind component ≥ 15 kt prevents take-off | `tailwind_18_kt`, deviation from 15 kt |
| Crosswind > 40 kt, including gusts, closes the runway | Mean crosswind component and gust crosswind component |
| A weaker tailwind can last up to 30 min before a change | Time series and duration of the uninterrupted interval, not just a single hourly average |

Examples from the challenge: 090°/20 kt gives approximately 18.8 kt tailwind component on direction 25; 330°/20 kt gives approximately 17.3 kt tailwind on RWY18.

Interpret the margin `limit - component` together with the operator: for tailwind, a margin of 0 means the prohibited threshold has been reached, while the crosswind threshold in the PDF is strictly `>40`. Store `ruleset_version` for such boundary conditions.

If both parallel directions are unfavourable because of crosswind, this should be a separate restriction status. A forced choice of 07/25 does not mean that operations are possible. Operating direction and runway availability are not the same target variable.

Fraport publicly describes a change at approximately 5 kt tailwind component, which differs from the 10 kt in the challenge. For comparison with the hackathon baseline, keep the PDF rules, and learn actual outcomes from independent observations. [Source for the actual operational context](https://www.fraport.com/de/nachhaltigkeit/nachbarschaftsdialog/laerm-und-luft/flugbetrieb/betriebsrichtung.html).

## Time, units and missing data

- Store all times as UTC with an explicit `Z`/offset. Use Europe/Berlin for display. During the change between summer and winter time, local time is not a unique key.
- Distinguish `observed_at`, `interval_start/end`, `issued_at`, `model_run_at`, `available_at`, `fetched_at`, `valid_time`. Model initialisation precedes publication; in testing, a run must not be available before its actual publication time. [Open-Meteo explanation of runs](https://open-meteo.com/en/docs/single-runs-api).
- `generationtime_ms` in the Open-Meteo response is the API request processing time, not the issue time of the weather forecast.
- Use knots for operational thresholds: m/s × 1.943844; km/h ÷ 1.852. Keep the original units as well. Bright Sky uses km/h for speed, and the verified Open-Meteo query explicitly requests `kn`.
- Average wind direction circularly or via u/v components; the average of 350° and 10° is not 180°. For the meteorological direction the wind blows from: `u=-V*sin(theta)`, `v=-V*cos(theta)`.
- Calm, variable direction and missing direction are three different states. `VRB` is not zero degrees. The absence of a reported gust in a METAR is not evidence that the gust is 0 kt.
- METAR visibility and clouds have their own units and codes. In the tested AWC JSON, `visib="6+"` is not six metres; raw `9999` means at least 10 km. Parse `CAVOK`, `NSC`, `BKN` and `OVC` correctly, without inventing an exact visibility/base.
- Filling a missing gust field must not silently turn an unknown gust component into "safe". Lower the estimate's quality or return `unknown` for the affected check.
- Check the last **valid record**, not just HTTP 200. Proposed staleness thresholds should be configurable per source and tied to the measured cadence.
- Keep the original METAR/TAF and the incoming forecast response: the parser can miss direction variability, special groups or later amendments.

## Actual outcomes, probabilities and testing

Do not merge four different kinds of data into one field: **weather measurement**, **numerical weather forecast**, **official/observed operations status** and **our model's prediction**.

For RWY18, separate:

- `rwy18_weather_usable`: estimate based on wind and the given rules.
- `rwy18_used`: whether a take-off was observed in a defined interval.
- `rwy18_operational_status`: confirmed open/closed/restricted.

The first can be calculated without flights. The second requires traffic data. The third requires a reliable operational source. Zero take-offs is not a negative label for the first or the third. If there are no actual labels, clearly report that the model has not yet been validated against actual operations; training on labels produced by the same rules does not prove improvement over the baseline.

Do not invent probabilities from the distance to a threshold. Obtain them from a model or ensemble members, then check calibration on separate dates. The share of ensemble members meeting a criterion is an initial estimate, not automatically a calibrated probability. "80%" must have a verifiable statistical meaning.

Test chronologically, with separate training, calibration and test sets, and prevent future target intervals from overlapping across the boundaries. For each moment t, use only inputs whose `available_at <= t`. A later TAF AMD/COR, reanalysis or subsequently corrected records must not slip in unnoticed as data known at the time.

| Result for the report | Why it is needed |
|---|---|
| Accuracy and balanced accuracy / F1 per direction | A dominant direction can hide weak detection of the rarer class |
| Brier score or log loss and a calibration check | Quality of the probabilities, not just the categories |
| Precision/recall of changes and change-time error | Changes are often the most important events for the operator |
| RWY18 recall of unusability and number of false alerts | Separate missed unfavourable conditions from overly frequent alerts |
| Number of cases, number of changes and coverage share | Shows how representative the evaluation is |
| The same metrics for 1, 6 and 24 h | Explicit requirement of the PDF |
| Comparison with the physical rules and with persistence of the current state | Needed to show the model's contribution |

The exact output for the jury (column names, test days, how the hour is labelled and the meaning of the RWY18 target) is not specified on the attached page. When joining with their dataset, this must be aligned; do not assume that one hour contains only one direction if a change occurred during it.

## Winter service (extension)

User-requested on 11 December 2026: `/api/winter` (`winter.json`, schema `winter-0.1`) holds a provisional rule baseline, DWD radar cells and the snow forecast. It is separate from `forecast.json`, which is unchanged. See `winter-service.md`.

Additions on 11 Dec 2026, all additive (`winter-0.1` readers keep working):
- `hours[]`: `t850_c`, `t925_c`, `surface_temp_c` (°C, nullable), `warm_layer` (bool or null), `mosmix` (`t2m_c`, `dew_c`, `t5cm_c`, `precip_mm`, `snow_equiv_mm`, `p_precip`, `p_solid`, `p_freezing`, `p_fog` in %; null if missing).
- Top level: `mosmix` (`issued_at`, `station`, `url`, `fetched_at`, `sha256`) and `observed` (`metar`, `metar_last_24h[]` with `time`, `wx`, `raw`, `temp_c`, `dew_c`, `winter_weather`, `snow`, `freezing`; `station` with `latest` {`time`, `t2m_c`, `t5cm_c`, `rh_pct`, `dew_c`, `precip_mm`} and `status`).
- `hours[].ml` (12 Dec 2026): `{p_winter_precip, p_precip, p_winter_if_precip}` (0–1) or null when an input is missing. Top-level `ml`: `model_version`, `status`, `target`, `target_kind` (`observed_weather_event_not_service_order`), `formula`, `created_at`. `/api/winter-model` serves `fra_forecast/models/snow-pp-v1-evaluation.json`. When `snow-mos-v2.json` exists, `hours[].ml` also has `p_winter_6h` (0–1, winter precipitation within the 6 h from that hour) and `model_6h`, and top-level `ml.window_model` is `{model_version, target, best_threshold, created_at}`; otherwise those are null or absent. `/api/winter-model-mos` serves `snow-mos-v2-evaluation.json` (404 until trained).
- Added on 12 Dec 2026 for snow-mos-v3 (additive; no existing field changed):
  - `hours[].cloud_cover_pct` gives ICON cloud cover in %.
  - When `snow-mos-v3.json` exists, `hours[].ml.model_6h` is `snow-mos-v3`.
  - `ml.window_model.other_models_available` is then `{gfs, ecmwf, ecmwf_max_lead_hours}`: whether the live GFS and ECMWF forecasts arrived. Otherwise it is null.
  - `/api/winter-model-mos` then serves `snow-mos-v3-evaluation.json`. It has the same format as v2's evaluation, and its comparators include GFS and ECMWF, which are also inputs.
- `/api/winter-field` (`winter-field-0.1`): `times[]`, `points[]` {`lat`, `lon`, `t2m_c[]`, `wet_bulb_c[]`, `precip_mm[]`, `snowfall_cm[]`}.
- `/api/winter-evaluation` (`winter-evaluation-0.1`): `label`, `label_kind`, `coverage`, `models`, `leads` {"1"|"6"|"24": {model: {n, events, hits, misses, false_alarms, pod, far, csi, brier, bss_vs_climatology}}}, `warning`.

## Out of scope for the first version

UV index, apparent temperature, air quality, soil moisture, solar radiation, multi-month climate averages, and data on passengers, gates, baggage and finances are not a priority for this task. Radar, satellite images, details of all flights and several parallel commercial weather APIs add work before the key problem of actual labels is solved.

If time is limited: **DWD wind + gusts, METAR, archived ICON runs, observed OD and status/use of 18, derived components, 48 hourly predictions, change time and data quality** make up a minimal meaningful set.

## Live aircraft (`/api/aircraft`, schema aircraft-0.1)

`generated_at`, `source` {name, url, licence, fetched_at, status, error?}, `radius_nm`, `board_generated_at`, `aircraft[]` with `hex`, `callsign`, `registration`, `aircraft_type`, `latitude`, `longitude`, `altitude_ft` (null on ground), `on_ground`, `ground_speed_kt`, `track_deg`, `vertical_rate_fpm`, `observed_at`, `board_flight` {id, number, operation, airport, at, time_basis} or null, and `limitations`. Live, cached 10 s, not stored. See docs/airport-traffic.md.

## Wind chart series (14 December 2026)

The runway 18 forecast panel ("Tailwind forecast") can show other wind quantities besides tailwind. The user picks one or several, or "All". The choice is kept in `localStorage` (`fra.windSeries`). All series are derived in the browser from the same forecast frame (`src/data/windSeries.ts`); the backend JSON is unchanged.

| Series | Derivation |
|---|---|
| Tailwind | `tailwindKt` |
| Headwind | `max(0, northKt)` |
| Crosswind | `crosswindKt` |
| Gust crosswind | `gustCrosswindKt` |
| Wind speed | `hypot(eastKt, northKt)` |
| Gusts | `gustKt` |

- Limit lines follow the selection: 15 kt departure tailwind, and 40 kt crosswind for crosswind and gust crosswind.
- Past issued forecasts and DWD measurements exist for tailwind only, so the other series start at the current time.
- With one series the chart keeps the filled area. With several, it draws plain lines, and the readout below the chart lists each value at the hovered or selected time.

The overview card (formerly "Tailwind · 48 h") has the same picker.
- It offers the six runway 18 series plus "Landing tailwind 07/25", computed for the hour's forecast operating direction.
- The default is take-off tailwind 18 plus landing tailwind. The choice is stored as `fra.overviewWindSeries`.
- Limit lines shown depend on the selection: take-off 15 kt, landing 10 kt, crosswind 40 kt.
- Landing tailwind is now drawn in green (categorical slot 6) instead of purple, so it stays distinct from the gusts series.

Follow-up (14 December 2026):
- **Map arrows:** the chart's selection is shared with the map (`useWindSeries`, same `localStorage` key). The map shows the selected quantities as arrows in a "Wind at runway 18" card in the lower-left corner (`src/WindVectors.tsx`), in the chart's colours, with every value listed below ("—" when not reported). The card keeps the arrows off the runways and labels. The wind-speed legend sits beside it. The card is hidden while air traffic is shown and on phones.
  - Arrows point where the air pushes an aircraft on 18: tailwind south, headwind north, crosswind to its side, wind speed and gusts along the wind vector.
  - Gusts are drawn dashed.
  - Values below 0.5 kt are listed as "0 kt" instead of drawn.
- **Limit colours:** each limit band and line takes the colour of the series it applies to. The 40 kt crosswind line alternates both colours when crosswind and gust crosswind are both selected.
- **Y axis zoom:** the axis follows the shown data (20 % headroom, at least 8 kt; ticks every 2, 5 or 10 kt). A limit is drawn only when the data reach 60 % of it; otherwise it is named at the top edge as "↑ limit" so the user still knows it exists.

## Map: whole-airport panel (14 December 2026)

Following Philipp's canvas design, the map view no longer has the "Westbound" badge or the "Runway 18 / Other runways" switch. The right side is one glass panel, "Frankfurt Airport", containing:

- the operating direction, with a short basis (reported / weather rule / learned model, plus certainty only when the model supplies it) and the next forecast change of direction;
- a one-line runway 18 row with the weather-rule status, the next change, tailwind and gust crosswind;
- restriction windows & flights (collapsed);
- the wind forecast.

Runway labels on the map are short ("25C ↗", "25L ↘"). They use the departure (orange) and landing (light blue) colours.

The former "Other runways" content (parallel-runway next movement and tailwind) is no longer shown on the map. The air-traffic view covers the parallel runways with observed movements.

No JSON change. Mobile layout is out of scope for now.

## Live direction check (`/api/operations-live`, schema operations-live-0.1, 14 December 2026)

Philipp asked for the operating direction to be live. The forecast snapshot only read the UNH page when the forecast was rebuilt; locally that was five days old. The new endpoint keeps two separate fields:

- `reported`: the UNH page "Aktuelle Betriebsrichtung" (source DFS), polled at most every 3 minutes. Fields: `operating_direction`, `since`, `observed_at`, `status` (`live`, or `stale` when the last poll failed and the previous value is kept). A changed state is appended to `operations-snapshots.jsonl` where the host can write.
- `observed`: take-offs and landings on 07L/25R, 07C/25C and 07R/25L seen in ADS-B over the last 30 minutes (the runway log plus aircraft at a runway now; one aircraft counts once). RWY 18 is not counted: it is departures-only and says nothing about 07/25. A direction is given only with at least 3 movements and at least 80 % in one direction; otherwise `status` is `too_few_movements`, `mixed` or `adsb_unavailable` and `direction` is null.
- `agreement`: `agree`, `differ` or `unknown`. It compares the two; it is not a label and never overrides either.

The map panel polls every 20 s. Under the operating direction it shows "DFS 25 since …" and "ADS-B 25 · 5 of 5 moves · 30 min" with "Match" or "Differs". For "now" the panel's direction uses the live DFS value ("reported live"); forecast hours are unchanged.

Limits: the ADS-B runway log only covers time the server was polled, and on serverless hosts each instance starts empty, so `observed` can say "too few moves" right after a cold start. DFLD (the noise-monitoring site) is not used live: its direction comes from Fraport data at half-hour resolution, its terms allow private non-commercial use only, and the host is not reachable from this environment.

## 3D airport prototype (canvas only, 14 December 2026)

Philipp asked for an experimental 3D model of the airport surroundings with real topography to show the wind more precisely. It is a canvas artboard ("3D-Flughafen · Wind über dem Gelände"), not part of the app yet. Raw WebGL, no library.

- Terrain: Terrain Tiles on AWS Open Data (terrarium, z13; mostly SRTM/EU-DEM), resampled to a 241 × 167 grid (about 100 m) over 24.3 × 16.7 km around FRA. Heights 82–366 m.
- Imagery: Esri World Imagery z14. Runways and terminals: the app's OpenStreetMap geometry; terminal height is a flat 20 m (no measured heights).
- Wind: DWD ICON-D2 via Open-Meteo at 10, 80, 120 and 180 m on a 9 × 7 grid, 25 hourly steps, one snapshot. Particles keep their height above ground; the wind is not adjusted to the terrain.

Next steps, not started: terrain-aware downscaling (for example WindNinja); Hessen DGM1 and LoD2 buildings (needs the host `gds.hessen.de`); live wind instead of the snapshot.

### Update: WindNinja terrain wind and canvas rendering (14 December 2026)

- The artboard has a switch "Gelände (WindNinja)" (default) / "Modell (ICON-D2)". `scene.json` gains `wind_terrain`: WindNinja (firelab/windninja, built from source, mass-conserving solver), one run per hour and height, initialised with the ICON-D2 domain-average wind, vegetation class `trees` for the whole domain, 150 m mesh, sampled onto 49 × 35 points. Scripts: `scripts/airport3d/`.
- Check at 11 UTC, 10 m: WindNinja 3.7–6.6 kt and 213–242° across the area (ICON-D2 4.3–7.5 kt). Higher up the terrain effect is smaller (180 m: 238–246°). Because the run starts from one average wind, it keeps the terrain effect but drops ICON-D2's own horizontal gradients.
- The design canvas does not give artboards WebGL, and project images only load through `fetch`. The artboard now loads the imagery with `fetch` and draws with Canvas 2D when WebGL is missing (100 m ground cells, coarser while dragging); WebGL is used where the browser offers it.
- The 3D view is not in the app and so not on Vercel.

### Update: real heights (14 December 2026)

- Terrain is now the Copernicus DEM GLO-30 surface model (DSM, includes forest canopy and buildings) on a 30 m grid (811 × 558), heights 81.5–379.3 m. Attribution is in the artboard's "Quellen und Grenzen". Script: `scripts/airport3d/4_dsm_scene.py`.
- Terminal heights are measured from the DSM (Terminal 1 about 15–19 m above the surrounding ground). Flugsteige G/H/J (Terminal 3) postdate the DSM and are set to an estimated 15 m.
- Default vertical scale is 1× ("Echt"); 2× and 4× remain as options. A low sun and a lower, closer camera make the genuinely flat relief readable.
- WindNinja still runs on bare terrain (vegetation class `trees`), not on the DSM.

### Update: building volumes and model base (14 December 2026)

Philipp said the real-height version still looked like a flat map. Changes:
- 26,705 buildings from Overture Maps (release 2026-11-18.0; OpenStreetMap ODbL plus Microsoft ML Buildings) are extruded as volumes, in `fra3d-buildings.json` (int16 stream). The selection keeps buildings of 200 m² and up, and 80 m² and up within 4.5 km of the airport.
- Height basis:
  - 36 % have an OSM height;
  - 15 % come from the floor count;
  - 6 % come from the Copernicus surface model minus a bare-ground estimate;
  - 43 % are estimated from building type or size.
  The artboard shows these shares.
- Bare ground is estimated with a grey opening (450 m) of the DSM. Under mapped buildings, the drawn ground uses this estimate, so buildings do not stand on their own surface bump. Forest stays in the surface model.
- The terrain is drawn as a block with side walls. The view presets are "Ganzes Modell" (the start view), "Flughafen", "Terminal 1" and "Bahn 18". A wind mast at the airport centre marks 10, 80, 120 and 180 m.
- In the Canvas 2D path, ground cells near the camera are finer (30–90 m).
- Scripts: `scripts/airport3d/5a_fetch_overture.py` and `5_buildings.py`.

### Update: area extended north to the Frankfurt skyline (14 December 2026)

- Bounds are now lon 8.40–8.74 and lat 49.955–50.13 (24.3 × 19.5 km). Before, the northern edge was 50.105.
- Rebuilt for the larger area:
  - imagery: 3072 px JPEG, kept under 2 MB because a larger file did not load in the canvas check;
  - DSM: 811 × 650 grid;
  - buildings: 35,863, including the skyline; Commerzbank Tower 259 m and Messeturm 257 m come from OSM heights;
  - surface-model building heights are capped at 120 m and all building heights at 300 m;
  - wind: a new ICON-D2 snapshot on a 9 × 8 grid, 14 Dec 14 UTC to 15 Dec 14 UTC;
  - WindNinja: 100 new runs on the larger DEM.
- New view preset "Skyline" and the labels "Frankfurt" and "Niederrad". Script for the wind fetch: `scripts/airport3d/1b_fetch_wind.py`.

### Update: precipitation, clouds and weather in the 3D prototype (23 December 2026)

Philipp asked to extend the weather model with precipitation and similar fields. What changed:
- **Data source:** wind and weather now come directly from DWD Open Data, ICON-D2 run 23 Dec 18 UTC, hours 0–24, on the native grid. Open-Meteo had hit its daily request limit. DWD has moved its NWP files to `weather/nwp/v1/m/icon-d2/p/<VAR>/…`; the old `weather/nwp/icon-d2/grib/` path returns 404.
- **New `weather` block in `fra3d-scene.json`** (9 × 8 grid, same times as `wind`), all forecast values, not observations:
  - hourly precipitation and snow (differences of TOT_PREC and SNOW_GSP+SNOW_CON);
  - CLCL, CLCM, CLCH and CLCT;
  - CEILING (m above mean sea level);
  - VMAX_10M gusts;
  - T_2M;
  - HZEROCL;
  - WW;
  - LPI.
- **WindNinja:** re-run on the new wind.
- **Artboard:**
  - a "Wetter" switch with "Niederschlag" and "Wolken";
  - falling rain streaks and snow dots near the camera, with density tied to the model rate (1.5 mm/h fills the pool; fall speed is for the eye, not to scale);
  - a patchy cloud sheet at CEILING height, with opacity from low and mid cloud cover broken up by a fixed noise pattern (illustration, not cloud structure);
  - a "Wetter am Flughafen" block with values at the airport centre and an hourly precipitation bar chart (rain and snow stacked; clicking a bar selects that hour).
- **Not done:** the DWD radar is not wired in. Observed precipitation (RADOLAN/RV composite on `weather/radar/`) would be a separate, clearly labelled observed layer.
- **Scripts:** `scripts/airport3d/6a_fetch_icon_d2.py` and `6b_icon_d2_to_scene.py`.

### Update: 3D view in the app (23 December 2026)

Philipp asked to have the 3D model with precipitation on Vercel, built from this branch, not `main`.
- **Where:** a new app mode **3D** (`#3d`), the fifth button in the header menu.
- **Code:**
  - `src/Airport3D.tsx` holds the panels in React.
  - `src/airport3d/engine.js` is the renderer, ported from the canvas artboard: WebGL, with Canvas 2D as fallback. The canvas runtime is replaced by a small state shim. The view now follows the window size, and the labels are in English like the rest of the app.
- **Data:** a static snapshot in `public/airport3d/`, about 6.6 MB:
  - `fra3d-scene.json`: terrain, ICON-D2 run 23 Dec 18 UTC, WindNinja wind and the `weather` block;
  - `fra3d-buildings.json`;
  - `fra3d-sat.jpg`.
  It is not refreshed live. The page says so under "Sources and limits". To refresh it, run `scripts/airport3d` steps 6a/6b and then WindNinja, and copy the three files.
- **Separate from the forecast models:** the 3D page does not touch the backend or the ML models. The ICON-D2 precipitation here is shown as a forecast. It is not yet a model input; see the open item below.
- **Local checks:** `npm run build` passes. The page was checked in Chromium with WebGL at 1440×900 and 1100×760:
  - precipitation and cloud layers render;
  - the bar chart selects the hour;
  - the "Overview" link returns to the overview.
- **Open item:** precipitation as a component of the forecast models. Two parts:
  - The winter model already uses ICON-EU precipitation.
  - The runway-direction model does not use precipitation. Adding it would need archived forecast runs with forecast-time inputs and an unseen-period evaluation.

## Update: operations console in the app (26 Dec 2026)

Requested by Philipp: the reduced console design from the canvas ("Ops-Konsole 2") with live data and a clock that is exact to the second. It opens with `#ops` or "Console" in the mode switch. The other views are unchanged. Files: `src/OpsConsole.tsx`, `src/data/ops.ts`, `src/ops.css`. No change to JSON fields.

- **Sources and polling:** `/api/aircraft` 5 s, `/api/operations-live` 20 s, `/api/forecast` and `/api/traffic` 60 s, `POST /api/refresh` every 10 min. Polling pauses in a hidden tab. An older snapshot from another server instance never replaces a newer one.
- **Clock:** UTC with seconds, Frankfurt time beside it. The device clock is corrected by the server's `Date` header if it is more than 2 s off.
- **Status next to the clock:** "Live" only if every source is within its limit: aircraft 30 s, reported direction 6 min, METAR 45 min, forecast 25 min, flight board 25 min. Otherwise it names the late source and its age. Selecting it lists all ages.
- **Failed aircraft poll:** the last positions stay, age visibly and drop out after 90 s. adsb.lol answered part of the requests with HTTP 429 in the development environment (26 Dec 2026), at 4 s and at 8 s spacing alike; whether Vercel is affected is not known. `/api/aircraft` therefore returns the last good snapshot, with its original time stamps, for up to 30 s after a failure and tries again on the next call.
- **Time:** the first timeline cell is the measured METAR wind, the others are forecast hours. "Now" is not rated usable or not usable, because the backend does not rate a METAR without gusts.
- **Headwind chart and "Tightest hour":** calculated from the mean forecast wind on the runway heading against the 10 kt landing or 15 kt departure limit. This is a rule value, not a probability.
- **Aircraft shown:** FRA traffic only. Unmatched aircraft above 10,000 ft are left out. Altitudes below 5,000 ft are converted from pressure altitude to height above sea level with the measured QNH.
- **Not included yet:** winter service. Ground time and taxi routes followed on the same day, see below.

## Update: ground, air and combined view with taxi routes (26 Dec 2026)

Requested by Philipp: switch between all aircraft on the ground (with taxiways), all aircraft landing or departing, and both together; time every aircraft on the ground, predict its route and predict it again when the operating direction changes.

- **Views:** `#ops` (All), `#ops/ground`, `#ops/air`. Files: `src/OpsConsole.tsx`, `src/OpsMap.tsx`, `src/opsShared.ts`, `src/data/ground.ts`, `src/data/ops.ts`, `src/ops.css`.
- **Ground time:** counted in the browser from received positions, while the console is open; kept in `sessionStorage`, so a reload does not restart it. It is exact only if the landing was seen. Otherwise it is a minimum and shown with "≥". An aircraft without signal stays listed, paler, for 3 min. Aircraft with the transponder off are not visible at all.
- **`GET /api/taxi-routes`** (schema `taxi-routes-0.1`, `fra_forecast/taxi_routes.py`), additive, polled every 10 s:
  - `aircraft[]`: `hex`, `observed_at`, `phase` (`departure`, `arrival`, `unknown`), `directions["25"|"07"]` with `runways` and `excluded`, `routes[runway]` with `path` ([lat, lon]), `taxiways`, `length_m`, `line_up_s` (`median`, `from`, `to`, `n`; seconds after `observed_at`; null with too few records).
  - Both operating directions are always included. The console uses the direction reported by DFS and switches the route as soon as that changes. "Test change to 07" (or 25) shows the effect beforehand.
  - The assigned runway is not published. Every possible runway is listed and none is a prediction of the assignment. A runway is left out if fewer than 4 % of at least 20 recorded departures from that spot used it.
  - Arrivals have no route, because their stand is not published. The flight board can already show the next departure of an aircraft that is taxiing in; where at most 2 % of recorded movements were departures, the position decides. On the four test days this recognised 1,151 of 1,285 arrivals and hit 4 of 680 departures.
- **Model:** taxiway network from OpenStreetMap, edge costs learned from recorded ADS-B taxi movements (12 days, 2 Nov to 9 Dec 2026). `scripts/taxi_model.py` rebuilds it.
- **Evaluation** on four later, unseen days (11, 18, 20 and 22 Dec 2026), 545 departures, runway given: 82 % of the later positions lie within 35 m of the predicted route, against 54 % for the shortest path. Line-up time is off by 115 s on average, against 161 s for a constant. Close to the runway a constant is better (69 s against 85 s). 265 runway exclusions, none wrong. The network was read from the map as of 16 Dec 2026. Only movements with a usable ADS-B track are in the evaluation.
- **Licence:** `fra_forecast/models/taxi-routes-v1.json.gz` is a database derived from adsb.lol and OpenStreetMap and is under ODbL 1.0, like its sources. It holds no registration, hex code, callsign or date, only the airline prefix.
- **Needed for operational use:** surface surveillance (A-SMGCS), off-block and in-block times, assigned runway and stand from Fraport.

## Update: decisions view and direction-change API (26 Dec 2026)

Requested by Philipp: an operator will not click through every aircraft, so the console now opens with what needs a decision. Weather is shown as a meteogram.

- **Views:** `#ops` is now Decisions; the former start view is `#ops/all`. Ground and Air are unchanged. Files: `src/OpsDecisions.tsx`, `src/data/directionChange.ts`.
- **`GET /api/direction-change`** (schema `direction-change-0.1`, `fra_forecast/direction_change.py`), additive, polled every 30 s:
  - `status`, `reason`, `direction`, `direction_basis` (`reported`, or `adsb_movements` if nothing is reported), `direction_since`, `alert_from_probability` (0.7).
  - `change`: `to`, `probability` (24 h), `alert`, `from`/`middle`/`until` (10/50/90 %), `tipping_point_kt`, `hours[]`. It is `null` if the wind forecast is older than 3 hours or the direction is unknown.
  - `hours[]`: `measured` (at least 5 ten-minute readings of the full hour), `forecast` with `low_kt`/`high_kt`, `change_probability`, `operating` (false from 23:00 to 05:00 local). Tailwind counts for the direction in use; negative is headwind.
  - `sources`: when the wind forecast was fetched, the latest station reading, and the last error of each.
- **Sources:** ICON-D2 wind through Open-Meteo at grid point 50.0380/8.5623 and the 10-minute wind of DWD station 1420. The server fetches each at most every 10 minutes and retries a failure after one minute. Another grid point or unit is refused, because the calibration belongs to this one. Compared on 26 Dec 2026, the API's wind speed was 0.97 to 0.99 times that of the native runs the model was calibrated on.
- **Ensemble:** the 20 runs of ICON-D2-EPS (Open-Meteo ensemble API, same grid point, fetched at most every 30 minutes) were drawn as thin lines until 30 Dec 2026 and are now only counted: `change.ensemble` with `runs` and `to_change`, `hours[].forecast.ensemble_kt`. A run counts if it alone makes a change in 24 hours more likely than not. The count does not enter `probability`, see `docs/direction-change-model.md`. Without the ensemble everything else keeps working.
- **Open-Meteo limit:** it sometimes answers HTTP 429. The console then says that the forecast is missing or how old it is.
- **To decide:** a direction change from 70 %, and a wind limit exceeded on runway 18 (15 kt) or for landing (10 kt) in the next 24 hours. For the limits the worse of the app's two wind forecasts counts, so a limit that All shows as exceeded is never missed here. An exceeded landing limit is part of a reported change, not a second decision.
- **Affected departures:** from 45 minutes before the change can start, aircraft received on the ground with their predicted route to the centre runway in both directions. Before that, only the departures on the flight board, without routes: stand and assigned runway are not published.
- **Checked / Not relevant** is kept in this browser only. The decision returns if the likely time moves by more than 2 hours.
- **Needed for operational use:** assigned runway, stand and off-block time from Fraport, and handled decisions shared between users.

## Update: take-off forecast for every flight and background clock (27 Dec 2026)

The Ground strip ("Next take-offs") has one forecast per aircraft received on the ground, next take-off first, 90 min ahead. The bar holds 8 of 10 recorded cases, the line in it is the middle one. The label gives the middle time and the way to every possible runway.

| Bar | Used when | Basis |
|---|---|---|
| filled | taxiing out | recorded times from the same spot to lift-off |
| outlined | at the stand, or just landed with a published next departure | flight-board time plus the recorded way out; the route starts at the published gate |
| outlined, wide | landed, no published departure | recorded turnarounds of that size that lasted longer than this one so far |
| none, "take-off not known" | nothing of the above | no estimate is made |

- File `fra_forecast/models/takeoff-v1.json`, built by `scripts/taxi_model.py takeoff` from 12 days (2,005 departures, 4,483 turnarounds) and scored on the 4 later days:
  - From the first taxiing position (420 departures): median error 86 s, mean 121 s. The same time for every departure: 156 s and 176 s. The 80 % bar held 75 % of cases, so it is slightly too narrow.
  - Turnaround from landing: median error 20 min for narrow-body (1,000 cases) and 63 min for wide-body (405). This is a usual duration, not a forecast for the flight.
  - **Not tested:** flight-board time plus way out, because past board data is not stored.
- The runway stays open wherever two are possible. The assigned runway, slots and clearances are not public.
- `/api/taxi-routes` adds `phase_from_position`, `route_from`, `size`, `next_departure`, `directions.*.takeoff`, `turnaround`, `takeoff_model`. `/api/aircraft` adds `next_departure`, `ground_since`, `ground_since_exact`. `/api/traffic` flights add `gate`. Arrivals now also have `directions`.
- A departing flight leaves the board early. An aircraft already on its way out was then shown as its next rotation (seen live: DLA5EV at runway 18 shown as "EN 284, 11:40"). The position now decides.
- An unset callsign (`@@@@@@@@`) counts as missing.

**Clock.** The console keeps polling in a background tab (every 20 to 30 s, browsers may slow it to once a minute) and stores the clocks in `localStorage`. The server instance keeps its own clock per aircraft and passes it on. A silence of up to 3 h at the same place (transponder off at the stand) belongs to the same stay.
**Limit:** nobody polls while no console is open, and a Vercel instance forgets its memory when it ends. Tracking around the clock needs a scheduled collector and a database; neither exists yet. The adsb.lol map host refuses automated clients, so past tracks of the day are not read from there.

## Update: 4-day outlook in Decisions (30 Dec 2026)

Requested by Philipp: more than the 24 hours shown so far, and a more readable picture of a wind change.

- **Decisions** has two periods, 24 hours and 4 days. Without an expected change it opens with 4 days, with one it opens with 24 hours. The outlook raises no decision; the warning stays with the tested 24-hour model.
- **4 days** (redrawn on 30 Dec 2026 after Philipp's feedback that grey hourly bars say little on a quiet day): one block per operating day says in words which direction is likely ("25 likely", "Open", "07 likely"), with the chance of the other one. Likely means from 70 %, open is 30 to 70 % (up to 5 calmer hours in between count as open, the range shown includes them); the chance of each hour is in the tooltip. Below, the wind on the direction in use: above zero it favours the other direction (amber), below zero the one in use. One mark names the hour closest to a change or the strongest tailwind. The band holds 8 of 10 hours. One sentence above says when the other direction becomes likely (two hours in a row from 70 %), and names a contradiction with the 24-hour forecast.
- **24 hours:** the 20 ensemble lines are gone, because they looked like probabilities and lie too close together. The scale follows the data.
- **`GET /api/direction-change`**, additive: `outlook` with `run`, `published_at`, `horizon_hours`, `tested[]` and `hours[]` (`from`, `operating`, `chance_07`, `tailwind_25_kt`, `range_50_kt`, `range_80_kt`, `lead_day`). Tailwind here always counts for 25. `outlook` can be there while `change` is `null`, because it has its own source. It is `null` if the run was published more than 14 hours ago. `ensemble_run` is the ECMWF ensemble behind the uncertainty, `null` if it was missing and the earlier model took over; `model` names the version; `sources.outlook_ensemble` has its age and error.
- **Source:** ECMWF IFS 0.25 degree, 4 runs a day, read from Open-Meteo's open data bucket on AWS (CC BY 4.0), so without the API's daily limit. New Python dependency: `omfiles`.
- **Model and test:** `docs/direction-outlook.md`.
- The Pencilrec knowledge page could not be read from this session; the knowledge check is open.

## Update: loading screen (30 Dec 2026)

- `src/LoadingScreen.tsx` replaces the illustrated 3D start scene. That scene showed wind and runway use that were not the real situation. The app no longer depends on `maplibre-gl`; the page `/how-it-works` still loads it by itself.
- **Console (`#ops`):** lists the six requests with their true state: waiting, time stamp of the data, or not available. The bar counts answered requests; it is not an estimate of time.
- **When the console opens:** as soon as every request is answered; after 10 s if the operating direction and its forecast are answered; after 20 s at the latest. At least one source must have delivered data. If all fail, the screen says so, keeps polling and opens by itself once data arrive.
- **Overview:** waits for `/api/forecast` alone, so it shows a moving line without a share.

## Update: uncertainty of the 4-day outlook (30 Dec 2026)

- **"Wind uncertain by"** gives, for each day of operation, half the width of the band (8 of 10 hours). It follows the spread of the 51 ECMWF ensemble runs, so it grows with lead time and most where the weather is undecided.
- **Chances** move towards 50 % when the runs lie apart. Values below 5 % read "under 5 %".
- **Accuracy** at the foot of the chart: share of hours with the right direction in the test, for day 1 and day 4. Method and test: `docs/direction-outlook.md`.
- **"Chance of 07" (or 25), hour by hour:** the curve behind the one number in each day's block, amber from 30 %. No curve during the night closure.
- **Compared with the run before:** `outlook.previous` has its `run` and `shift` (`from`, `chance_07`, `previous_chance_07`; `null` if no hour moved unusually), each hour has `previous_chance_07` (`null` in the last 6 hours, which the older run does not cover). `outlook.previous` is `null` if that run or its ensemble is missing; `sources.outlook_previous` then names the error. The older run is read from the archive, so no storage of our own is needed.

## Update: look back (31 Dec 2026)

`GET /api/direction-past/YYYY-MM-DD` (`direction-past-0.1`), days from 1 Dec 2026 on; 400 for other days, 503 with `error` if an archive cannot be read or the direction of that day is unknown.

- `forecast_at` (09:00 UTC of that day), `direction` (in use then), `outlook` as in `/api/direction-change` without `previous`; each hour also has `measured_25_kt` (tailwind on 25, `null` while missing or not over) and `used` (`07`, `25` or `null`).
- `score`: `wind_hours`, `wind_off_kt`, `inside_80`, `direction_hours`, `direction_right`, hours of operation only.
- In the console: "Look back" beside "24 hours" and "4 days". Green is measured in every chart, white is forecast. Method: `docs/direction-outlook.md`.

## Update: measured wind corrects the next hours (31 Dec 2026)

`outlook.measured_until` is the last station reading used to correct the next hours, `null` without recent readings. `tailwind_25_kt`, both ranges and `chance_07` include the correction; the range is narrow at first and widens over about 12 hours. The run before is corrected with the same readings, so `shift` still shows the weather model only. Method and test: `docs/direction-outlook.md`.

## Update: earlier forecast over the measured wind in the 24-hour view (31 Dec 2026)

`GET /api/direction-change`, additive:

- `change.hours[]` now starts 6 hours before the current one (was 4). Past hours have `earlier` (`tailwind_kt`, `low_kt`, `high_kt`): the forecast as it stood at `change.earlier.forecast_at`, 6 hours before the current hour. It is `null` from the current hour on, where `forecast` begins.
- `change.earlier`: `forecast_at`, `run`, `hours` compared, `off_kt` (mean absolute difference to the measured tailwind), `inside` (hours within the range). `null` if the run could not be read; the console then says so and shows the measurements alone.
- Method: the ICON-D2 run that was the newest one published by then (publication time from the archive), corrected only with station readings that had arrived by then (20 minutes delay), same model and error paths as the live forecast.
- Source: native ICON-D2 runs in Open-Meteo's open data on AWS (CC BY 4.0), same grid point as the live forecast, read with `omfiles`. Not the Single Runs API, which answered HTTP 429 in a test. Checked at most every 10 minutes, downloaded once per run. State in `sources.earlier`.
- Console: past hours have a darker background and the word "Past", the earlier forecast is grey, the measured wind green.
