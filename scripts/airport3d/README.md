# 3D airport prototype: scene and WindNinja wind

Builds the data for the canvas artboard "3D-Flughafen · Wind über dem Gelände". Run in a scratch folder with this layout: `fra3d/` (steps 1, 4) and `wn/` (steps 2, 3, build).

1. `1_build_scene.py` (in `fra3d/`): terrain tiles (AWS Open Data, terrarium z13), Esri imagery z14, runways/terminals from `public/data/frankfurt-airport.geojson` → `scene.json`, `fra3d-sat.jpg`. The ICON-D2 wind block (Open-Meteo, 10/80/120/180 m, 9 × 7 points, 25 hours) was added by a short inline step; see `docs/app-data.md`.
2. `build_windninja.sh` (in `wn/`): builds the WindNinja CLI from github.com/firelab/windninja on Ubuntu 24.04 (needs libgdal-dev, libboost-*, libnetcdf-dev, libshp-dev). CLI only; no GUI, OpenFOAM, NOMADS or phone-home.
3. `2_build_dem.py` (Python with GDAL, here `/usr/bin/python3.12`): the terrain mosaic as a GeoTIFF, then `gdalwarp -t_srs EPSG:32632 -tr 60 60 -te_srs EPSG:4326 -te 8.37 49.94 8.77 50.12 dem3857.tif dem.tif`.
4. `3_run_windninja.py`: one mass-conserving run per hour and height (100 runs, about 3 s each), initialised with the ICON-D2 domain-average wind at that height, vegetation `trees`, 150 m mesh; samples the result onto a 49 × 35 grid and adds `wind_terrain` to `scene.json`.
