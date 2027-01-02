"""Builds the /data-sources page (fra_forecast/presentation/sources.html, static, works without JS).

Edit the SOURCES list here, then run: python3 scripts/build_sources_page.py
"""
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "fra_forecast" / "presentation" / "sources.html"
STATUS = {
    "live": ("In the app", "ok"),
    "train": ("Training & evaluation", "info"),
    "planned": ("Planned", "warn"),
    "missing": ("Missing · needed", "bad"),
}
GROUPS = [
    ("measure", "Measurements at the airport", "What actually happened: the ground truth for wind, weather and the training targets."),
    ("forecast", "Weather forecasts", "Numerical models. Only runs that existed at forecast time may be used as inputs, so past runs are kept as they were issued."),
    ("radar", "Radar", "Where precipitation is now, where it was in the last hour and where it moves in the next two hours."),
    ("winter", "Winter-service labels & surface", "What a winter-service model must learn from. Most of this is not public yet: it is the biggest gap."),
    ("ops", "Airport operations & traffic", "Operating direction, flights and aircraft positions. Kept separate from weather suitability."),
    ("geo", "Maps & geometry", "Static map data and imagery behind the map views."),
]
# (group, name, url, status, says, use, limits, licence)
SOURCES = [
    ("measure", "DWD station 01420 Frankfurt/Main · 10-minute wind and gusts", "https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/10_minutes/", "live",
     "Mean wind speed and direction (FF_10, DD_10) and the strongest gust (FX_10) every 10 minutes, with a quality level per value.",
     "Latest measurement in the app (hour 0), the ‘measured’ line in the charts, and the training target for the wind model (26,358 measurements).",
     ["One point on the airfield, not each runway.", "The ‘now’ file is updated about hourly; the newest values are not yet quality-checked and are shown as provisional (QN 2/3 checks).", "−999 marks missing values; speeds are in m/s."],
     "DWD, CC BY 4.0"),
    ("measure", "METAR / SPECI and TAF for EDDF (Aviation Weather Center)", "https://aviationweather.gov/data/api/", "live",
     "Aerodrome reports: wind, gusts, visibility, cloud, temperature, dew point and present weather such as SN (snow), FZRA (freezing rain) or FZFG (freezing fog). The TAF is the official aerodrome forecast.",
     "Live context next to the DWD measurement; the present-weather codes of the last ~15 days are logged and used as proxy labels (snow, freezing precipitation, ice pellets, graupel, freezing fog) in the winter evaluation.",
     ["The API keeps only recent days, not a multi-year archive.", "The TAF covers about 24–30 h, not 48 h.", "Present weather says what fell, not whether winter service was ordered."],
     "US public data (NOAA/NWS)"),
    ("measure", "DWD station 01420 · 10-minute temperature and precipitation", "https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/10_minutes/", "live",
     "Air temperature at 2 m and 5 cm above ground, humidity and dew point (TU), and 10-minute precipitation amount and indicator (nieder).",
     "“Observed now” on the winter dashboard and the Observations map layer; 5 cm temperature as a ground-frost proxy.",
     ["‘now’ files are not quality-controlled: shown as provisional.", "5 cm above grass is not the runway surface.", "The precipitation indicator does not separate snow from rain."],
     "DWD, CC BY 4.0"),
    ("measure", "DWD station 01420 · hourly history (present weather, precipitation form, temperature, dew point)", "https://opendata.dwd.de/climate_environment/CDC/observations_germany/climate/hourly/", "train",
     "Hourly reports since 2000: present weather WW (manual SYNOP until 2022, then automatic wawa), precipitation amount and form (WRTR: rain / snow / both), air temperature and dew point.",
     "Training and test labels of the snow model snow-pp-v1: about 35,000 cold-season precipitation hours; winters 2023/24-2025/26 kept unseen for the test.",
     ["WW is reported only in about a third of the hours; unreported hours are left out, not counted as dry.", "WRTR cannot show freezing rain.", "The 2022 switch to automatic reports changes how borderline cases are classified; the model is recalibrated on 2021/22-2022/23."],
     "DWD, CC BY 4.0"),
    ("measure", "METAR archive EDDF (Iowa Environmental Mesonet)", "https://mesonet.agron.iastate.edu/request/download.phtml", "train",
     "Multi-year archive of EDDF METAR/SPECI, including the raw report text.",
     "Check of time alignment (UTC vs. Frankfurt time) for the operating-direction labels; candidate source of historical snow/ice reports.",
     ["Third-party archive: coverage must be checked per period.", "Routine and special reports have to be merged carefully."],
     "IEM, public"),
    ("forecast", "DWD ICON-D2 → ICON-EU via Open-Meteo (icon_seamless)", "https://open-meteo.com/en/docs/dwd-api", "live",
     "Hourly forecast for 48 h: wind and gusts, temperature, dew point, precipitation, snowfall, snow depth, freezing level and weather code. ICON-D2 has 2.2 km resolution, ICON-EU 7 km for the later hours.",
     "Basis of the 48-hour wind outlook and the winter-service rules (wet-bulb temperature is derived from it).",
     ["One grid point for the airport.", "The free API is for non-commercial use and has a daily request limit (it was reached once in testing on 11 Dec 2026).", "Open-Meteo relays the DWD model: it is not an independent second opinion."],
     "Open-Meteo CC BY 4.0, data DWD"),
    ("forecast", "Archived ICON runs (Open-Meteo Single Runs)", "https://open-meteo.com/en/docs/single-runs-api", "train",
     "Complete past model runs as they were issued (715 ICON-EU runs, four a day).",
     "Snow model: 502 ICON-EU runs (00/12 UTC). April-mid October 2026 calibrate the chance of precipitation and the temperature error; from 15 October 2026 they are the forecast-time test (1 / 6 / 8 / 24 h).",
     ["For most models the archive starts on 2 April 2026: the current winter (2026/27) is the first one covered.", "A run's start time is not the moment it became public."],
     "Open-Meteo CC BY 4.0"),
    ("forecast", "GFS via Open-Meteo", "https://open-meteo.com/en/docs/gfs-api", "train",
     "A second, independent global model (NOAA).",
     "Comparison source in the model comparison; not ranked.",
     ["Coarser than ICON over Germany."],
     "Open-Meteo CC BY 4.0, data NOAA"),
    ("forecast", "DWD MOSMIX for station 10637 Frankfurt/M", "https://opendata.dwd.de/weather/local_forecasts/mos/MOSMIX_L/single_stations/10637/kml/", "live",
     "DWD's statistically post-processed point forecast for about 10 days: temperature, dew point, 5 cm temperature, precipitation and probabilities of precipitation, solid precipitation (wwS), freezing precipitation (wwZ) and fog.",
     "Benchmark rows in the winter timeline and hour detail; scored alongside our rules in the 1 / 6 / 24 h evaluation (P(solid) + P(freezing)).",
     ["KML in kelvin and kg/m²; “-” marks a missing value.", "Only the latest run is published: past runs exist only from our own log.", "A station forecast, not a runway forecast."],
     "DWD, CC BY 4.0"),
    ("forecast", "ICON profile and ground temperature (Open-Meteo icon_seamless)", "https://open-meteo.com/en/docs/dwd-api", "live",
     "Temperature at 850 hPa (about 1.5 km) and 925 hPa (about 750 m) and soil-surface temperature (0 cm), hourly.",
     "Warm layer aloft over a frozen ground → freezing rain; ground temperature as a proxy for frost and refreezing.",
     ["Soil temperature of the model grid cell is not the runway surface temperature.", "Same model as the main forecast: no independent check."],
     "Open-Meteo CC BY 4.0, data DWD"),
    ("forecast", "Regional ICON field (6 × 6 points, Open-Meteo)", "https://open-meteo.com/en/docs/dwd-api", "live",
     "Temperature, wet-bulb temperature, precipitation and snowfall on a coarse 6 × 6 grid over Germany, 48 h.",
     "“Snow line · ICON” layer on the split map: where precipitation would fall as snow, sleet or rain at the selected time.",
     ["Coarse grid (1.4° × 1.6°): orientation, not a cell-by-cell type.", "Refreshed at most hourly to stay inside the free daily request limit."],
     "Open-Meteo CC BY 4.0, data DWD"),
    ("forecast", "ICON-EPS ensemble (Open-Meteo Ensemble API)", "https://open-meteo.com/en/docs/ensemble-api", "planned",
     "Many forecast members for the same time. Their spread gives the uncertainty, e.g. ‘18 of 40 members show snow’.",
     "Would turn the rule baseline into probabilities.",
     ["Not reachable from the development environment yet.", "Individual members are archived only 3 days: we have to store our own copies from day one."],
     "Open-Meteo CC BY 4.0, data DWD"),
    ("radar", "DWD RADVOR composite RV", "https://opendata.dwd.de/weather/radar/composite/rv/", "live",
     "Precipitation rate on a 1 km grid over Germany every 5 minutes: an analysis plus a nowcast up to +120 min.",
     "Snow cells on the split map, their motion, the time a cell reaches FRA and the radar nowcast at the airport.",
     ["Radar sees precipitation, not its type: the cell type uses the airport's wet-bulb forecast.", "A nowcast extrapolates motion; its skill fades after about 1–2 h.", "We use one regional motion vector and pool to 4 km.", "About 4 MB per file: we keep URL, time and hash, not the file."],
     "DWD, CC BY 4.0"),
    ("radar", "DWD RADOLAN RY", "https://opendata.dwd.de/weather/radar/radolan/ry/", "live",
     "Measured precipitation rate, 5-minute steps, same grid as RV.",
     "The past hour (−60 to −15 min) on the radar time slider.",
     ["A radar estimate, not a rain-gauge measurement; gauge-adjusted products appear later.", "A missing frame is skipped, never filled."],
     "DWD, CC BY 4.0"),
    ("radar", "DWD hydrometeor classification", "https://opendata.dwd.de/weather/radar/", "planned",
     "Precipitation type per radar pixel (rain, snow, graupel, …) from polarimetric radar.",
     "Would replace the single airport wet-bulb type for each cell.",
     ["Not yet evaluated for usable format and latency."],
     "DWD, CC BY 4.0"),
    ("winter", "Fraport winter-service records", None, "missing",
     "When which level (light / moderate / heavy) was ordered and carried out, and for which areas.",
     "The training labels. Without them we can predict winter weather, not winter-service orders.",
     ["Level definitions are unknown: our thresholds are placeholders.", "Needs a request to Fraport."],
     "—"),
    ("winter", "Runway surface temperature and state (Fraport sensors)", None, "missing",
     "Temperature and state (dry, wet, ice) of the runway surface.",
     "Glaze ice and frost form when the surface, not the air, is below 0 °C and below the dew point.",
     ["Not public. Proxies now connected: DWD 5 cm temperature at station 01420 and ICON soil temperature (0 cm)."],
     "—"),
    ("winter", "SNOWTAM / runway condition reports (ICAO GRF)", None, "missing",
     "Official reports of contaminants and runway condition codes during winter operations.",
     "Closest public proxy for when winter service mattered on the runways.",
     ["Whether a historical archive is accessible is not checked yet."],
     "—"),
    ("ops", "DFLD operating-direction displays", "https://www.dfld.de/Mess/Language/MessHelpG.html", "train",
     "Half-hourly display of the operating direction (07 / 25), based on Fraport.",
     "Labels for the operating-direction model: 182 days, 4,259 hours where neighbouring displays agree.",
     ["A proxy for stable states, not exact switch times.", "The sampling instant is unverified; redistribution rights are unverified."],
     "DFLD, rights unverified"),
    ("ops", "Umwelthaus (UNH) current operating direction", "https://www.umwelthaus.org/fluglaerm/anwendungen-service/aktuelle-betriebsrichtung-und-prognose/", "live",
     "The current direction 07 or 25 and since when it applies; DFS named as source.",
     "‘Reported operations’ label on the map.",
     ["No public archive API."],
     "UNH, display only"),
    ("ops", "Fraport passenger flight boards", "https://www.frankfurt-airport.com/en/flights-and-transfer/departures.html", "live",
     "Arrivals and departures for the next 48 h with scheduled and estimated times and status.",
     "Air-traffic panel, Runway 18 departure assessments and the parallel-runway view.",
     ["Passenger flights only; cargo and private flights may be missing.", "Board times are not wheels-off or touchdown times.", "No runway assignments and no positions."],
     "Fraport website, display only"),
    ("ops", "adsb.lol ADS-B positions", "https://api.adsb.lol/docs", "live",
     "Live aircraft positions, altitude, speed and track within 60 NM of FRA.",
     "Plane layer on the map; linked to a board flight only when the callsign equals the flight number.",
     ["Volunteer receivers: coverage gaps are possible.", "Many airline callsigns (e.g. DLH7PV) do not match flight numbers and stay unmatched.", "Live only, not stored; no runway is inferred from a position."],
     "ODbL 1.0"),
    ("ops", "adsb.lol recorded taxi movements", "https://github.com/adsblol/globe_history_2026", "live",
     "Recorded ADS-B tracks on the ground at FRA for 16 days between 2 Nov and 22 Dec 2026.",
     "Trains and tests the taxi-route forecast of the operations console: 12 training days, 4 later test days.",
     ["Aircraft without a usable signal on the ground are missing.", "No assigned runway, stand or off-block time.", "The shipped model holds no registration, hex code, callsign or date."],
     "ODbL 1.0"),
    ("geo", "OpenStreetMap airport geometry", "https://www.openstreetmap.org/copyright", "live",
     "Runway centrelines, taxiways, stands, aerodrome boundary and terminal outlines for EDDF.",
     "Runway highlights and labels on the map; the taxiway network of the route forecast.",
     ["A static extract, not a feed of runway availability."],
     "© OpenStreetMap contributors, ODbL"),
    ("geo", "Esri World Imagery / OpenStreetMap tiles", "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer", "live",
     "Satellite background (Esri) and the optional street map (OSM).",
     "Map backgrounds.",
     ["Provider terms apply; choose a production tile provider before wider use."],
     "Esri, Vantor, Earthstar Geographics; OSM tile policy"),
    ("geo", "Natural Earth 1:50m countries", "https://www.naturalearthdata.com/", "live",
     "Country outlines.",
     "Germany outline and the darkened surroundings on the radar split map.",
     ["Generalised at 1:50m: borders are approximate."],
     "Public domain"),
]
REFERENCES = [
    ("Stull (2011): Wet-bulb temperature from relative humidity and air temperature", "https://doi.org/10.1175/JAMC-D-11-0143.1",
     "Formula we use for the wet-bulb temperature. Empirical; valid roughly for −20 to 50 °C and 5–99 % humidity, with errors of about ±1 °C."),
    ("Jennings et al. (2018): Spatial variation of the rain–snow temperature threshold", "https://www.nature.com/articles/s41467-018-03629-7",
     "Rain and snow are equally likely at about 1.0 °C air temperature on average (95 % of stations −0.4 to 2.4 °C); methods with humidity predict the phase better."),
    ("Reeves et al.: precipitation-type algorithms and observation uncertainty (NOAA)", "https://repository.library.noaa.gov/view/noaa/32169/noaa_32169_DS1.pdf",
     "Snow and rain are identified well; separating freezing rain from ice pellets is the known weak spot of classic algorithms."),
    ("Road-surface nowcasting (ESSL 2013 poster)", "https://www.essl.org/ECSS/2013/programme/poster/99.pdf",
     "4-hour surface temperature forecasts with an RMSE of about 1.5 °C; ice detection rates 0.89–0.98. Orientation only: other definitions than ours."),
    ("DMI Road Weather Model verification (Technical Report 08-09)", "https://www.dmi.dk/fileadmin/Rapporter/TR/tr08-09.pdf",
     "Example of a seasonal verification of surface temperature and dew point for winter road services."),
]


def card(group, name, url, status, says, use, limits, licence):
    label, tone = STATUS[status]
    title = f'<a href="{escape(url)}">{escape(name)}</a>' if url else escape(name)
    items = "".join(f"<li>{escape(x)}</li>" for x in limits)
    return f'''        <article class="source glass" data-status="{status}">
          <header><h3>{title}</h3><span class="chip {tone}">{label}</span></header>
          <dl>
            <div><dt>What it tells us</dt><dd>{escape(says)}</dd></div>
            <div><dt>How we use it</dt><dd>{escape(use)}</dd></div>
            <div><dt>Limitations</dt><dd><ul>{items}</ul></dd></div>
          </dl>
          <p class="licence">{escape(licence)}</p>
        </article>'''


counts = {k: sum(1 for s in SOURCES if s[3] == k) for k in STATUS}
summary = "".join(f'<button class="filter" data-filter="{k}" aria-pressed="false"><span class="chip {STATUS[k][1]}">{STATUS[k][0]}</span><b>{counts[k]}</b></button>' for k in STATUS)
sections = []
for key, title, intro in GROUPS:
    cards = "\n".join(card(*s) for s in SOURCES if s[0] == key)
    sections.append(f'''    <section class="group" id="{key}" aria-labelledby="{key}-title">
      <h2 id="{key}-title">{escape(title)}</h2>
      <p class="intro">{escape(intro)}</p>
      <div class="sources">
{cards}
      </div>
    </section>''')
refs = "".join(f'<li><a href="{escape(u)}">{escape(t)}</a><p>{escape(d)}</p></li>' for t, u, d in REFERENCES)
nav = "".join(f'<a href="#{k}">{escape(t)}</a>' for k, t, _ in GROUPS) + '<a href="#references">Research</a><a href="#rules">Rules</a>'

OUT.write_text(f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#1c2925">
  <meta name="description" content="Every data source behind FRA Operations Forecast: what it tells us, how we use it and where its limits are.">
  <title>Data sources · FRA Operations Forecast</title>
  <link rel="stylesheet" href="/how-it-works/style.css">
  <link rel="stylesheet" href="/data-sources/sources.css">
  <script src="/data-sources/sources.js" defer></script>
</head>
<body>
  <a class="skip-link" href="#main">Skip to content</a>
  <svg width="0" height="0" aria-hidden="true" style="position:absolute"><symbol id="i-back" viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></symbol></svg>
  <header class="site-header glass">
    <a class="brand" href="/#dashboard" aria-label="FRA Operations Forecast dashboard">
      <svg viewBox="0 0 256 256" width="26" height="26" aria-hidden="true"><path fill="currentColor" d="M48 212V84C48 48 72 28 108 28H224L188 64H112C94 64 84 72 84 90V108H196L160 144H84V212Q84 216 80 216H52Q48 216 48 212Z"/></svg>
      <span><strong>FRA</strong> Operations Forecast</span>
    </a>
    <a class="back-link" href="/#dashboard"><svg class="icon" aria-hidden="true"><use href="#i-back"/></svg>Dashboard</a>
  </header>

  <main id="main" class="sources-page">
    <section class="sources-hero">
      <h1>Where our data<br>comes from.</h1>
      <p class="lede">Every source behind the forecasts, the map and the winter service: what it tells us, how we use it, and where it stops being reliable.</p>
      <div class="status-filter" role="group" aria-label="Filter by status">{summary}</div>
      <p class="filter-hint">Select a status to show only those sources. Last reviewed 11 December 2026.</p>
      <nav class="jump" aria-label="Sections">{nav}</nav>
    </section>

{chr(10).join(sections)}

    <section class="group" id="references" aria-labelledby="references-title">
      <h2 id="references-title">Research we rely on</h2>
      <p class="intro">Physics and benchmarks behind the winter-service rules. Values come from different studies and definitions: they are orientation, not a direct comparison with our results.</p>
      <ol class="references glass">{refs}</ol>
    </section>

    <section class="group" id="rules" aria-labelledby="rules-title">
      <h2 id="rules-title">Rules for every source</h2>
      <ul class="rules">
        <li class="glass"><h3>Only what was known at the time</h3><p>A forecast for a past moment may only use model runs and measurements that existed then. Later corrections and reanalyses are never inputs.</p></li>
        <li class="glass"><h3>Observed, forecast and predicted stay apart</h3><p>Measurements, weather-model forecasts and our own predictions are stored and labelled separately, with source URL, fetch time and hash.</p></li>
        <li class="glass"><h3>No invented labels or probabilities</h3><p>Missing data stays missing. The winter-service levels are a rule baseline: no calibrated probability is shown until ensembles and Fraport records exist.</p></li>
        <li class="glass"><h3>Weather is not runway status</h3><p>Wind and winter suitability are weather assessments. They are not runway clearance, official runway status or ATC assignments.</p></li>
      </ul>
    </section>
  </main>

  <footer><span>FRA Operations Forecast · FraAlliance / AI Week 2026</span><span><a href="/how-it-works">How our ML works</a> · Research prototype</span></footer>
</body>
</html>
''')
print(OUT, len(SOURCES), counts)
