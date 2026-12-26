# 3D airport prototype: scene and WindNinja wind

Builds the data for the canvas artboard "3D-Flughafen · Wind über dem Gelände". Run in a scratch folder with this layout: `fra3d/` (steps 1, 4) and `wn/` (steps 2, 3, build).

1. `1_build_scene.py` (in `fra3d/`): terrain tiles (AWS Open Data, terrarium z13), Esri imagery z14, runways/terminals from `public/data/frankfurt-airport.geojson` → `scene.json`, `fra3d-sat.jpg`. The ICON-D2 wind block (Open-Meteo, 10/80/120/180 m, 9 × 8 points, 25 hours) comes from `1b_fetch_wind.py`.
2. `build_windninja.sh` (in `wn/`): builds the WindNinja CLI from github.com/firelab/windninja on Ubuntu 24.04 (needs libgdal-dev, libboost-*, libnetcdf-dev, libshp-dev). CLI only; no GUI, OpenFOAM, NOMADS or phone-home.
3. `2_build_dem.py` (Python with GDAL, here `/usr/bin/python3.12`): the terrain mosaic as a GeoTIFF, then `gdalwarp -t_srs EPSG:32632 -tr 60 60 -te_srs EPSG:4326 -te 8.37 49.94 8.77 50.145 dem3857.tif dem.tif`.
4. `3_run_windninja.py`: one mass-conserving run per hour and height (100 runs, about 3 s each), initialised with the ICON-D2 domain-average wind at that height, vegetation `trees`, 150 m mesh; samples the result onto a 49 × 35 grid and adds `wind_terrain` to `scene.json`.

## Weather from DWD Open Data (replaces the Open-Meteo wind)

6. `6a_fetch_icon_d2.py RUN raw/`: one ICON-D2 run (for example `2026-12-23T18:00`) from `opendata.dwd.de/weather/nwp/v1/m/icon-d2/p/` (the new layout). Fetches about 780 GRIB2 files, roughly 480 MB:
   - hours 0–24;
   - surface fields;
   - U/V on model levels 59–65;
   - HHL;
   - CLAT/CLON.
   The server often drops connections, so the script retries.
7. `6b_icon_d2_to_scene.py raw/ RUN scene_in.json scene_out.json` (needs `pip install eccodes`): maps the native triangular grid to the 9 × 8 scene grid (inverse-distance weighting of the 4 nearest cells; WW uses the nearest cell only).
   - Wind at 80, 120 and 180 m is interpolated between model levels, using HHL.
   - It writes `wind` and `weather` and drops the old `wind_terrain`.
   - Then run `3_run_windninja.py <scene_out.json>` on the new scene.
