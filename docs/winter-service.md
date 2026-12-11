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
- **Model inputs:** every refresh appends the hourly inputs and radar features to `winter/features.jsonl`. This is a training-ready input log. It contains no labels.

## Not implemented / open

- **Probabilities stay `null`.** An ensemble (for example ICON-D2-EPS from `ensemble-api.open-meteo.com`, which this environment's network does not allow) would give member fractions. A calibrated probability also needs labels.
- **No trained model.** It needs Fraport winter-service records with time, level and area as labels. Without them no accuracy can be reported. METAR SN/FZRA can serve as a proxy for snowfall, not for service orders.
- **Precipitation type of radar cells:** each cell uses the airport's wet-bulb forecast, not a per-cell type. DWD's hydrometeor classification could replace this.
- **Not checked with live data:** on 11 Dec 2026 Open-Meteo returned 429 (daily limit) for this environment. The snow-forecast parser is tested with fixtures. The live DWD radar was parsed successfully (about 51–61 cells, motion towards SE at about 60 km/h).
