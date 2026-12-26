import json, math, subprocess, os, sys
import numpy as np
from osgeo import gdal, osr
gdal.UseExceptions()
WN = os.path.abspath('windninja/build/src/cli/WindNinja_cli')
SCENE = sys.argv[1] if len(sys.argv) > 1 else '../fra3d/scene.json'  # scene to read and update
scene = json.load(open(SCENE)); w = scene['wind']
lv, times, n = w['levels_m'], w['times'], w['nx'] * w['ny']
os.makedirs('runs', exist_ok=True)
# local sampling grid over the 3D extent (row 0 = south, like the ICON grid)
NXS, NYS = 49, 35
lons = np.linspace(w['lon'][0], w['lon'][1], NXS); lats = np.linspace(w['lat'][0], w['lat'][1], NYS)
src = osr.SpatialReference(); src.ImportFromEPSG(4326); src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
dst = osr.SpatialReference(); dst.ImportFromEPSG(32632)
tr = osr.CoordinateTransformation(src, dst)
pts = [tr.TransformPoint(float(lo), float(la))[:2] for la in lats for lo in lons]
U, V, inputs = [], [], []
for ti, t in enumerate(times):
    for li, h in enumerate(lv):
        base = (ti * len(lv) + li) * n
        u = np.mean(w['u'][base:base + n]); v = np.mean(w['v'][base:base + n])   # u east, v south (kt)
        spd = math.hypot(u, v); frm = (math.degrees(math.atan2(-u, v)) + 360) % 360   # direction the wind comes from
        out = f'runs/{ti:02d}_{h:03d}'; os.makedirs(out, exist_ok=True)
        if not any(f.endswith('_vel.asc') for f in os.listdir(out)):
            r = subprocess.run([WN, '--num_threads', '4', '--elevation_file', 'dem.tif', '--initialization_method', 'domainAverageInitialization',
                '--input_speed', f'{max(spd, 0.1):.2f}', '--input_speed_units', 'kts', '--input_direction', f'{frm:.0f}',
                '--input_wind_height', str(h), '--units_input_wind_height', 'm', '--output_wind_height', str(h), '--units_output_wind_height', 'm',
                '--output_speed_units', 'kts', '--vegetation', 'trees', '--mesh_resolution', '150', '--units_mesh_resolution', 'm',
                '--write_ascii_output', 'true', '--ascii_out_resolution', '150', '--units_ascii_out_resolution', 'm',
                '--write_goog_output', 'false', '--write_shapefile_output', 'false', '--write_farsite_atm', 'false', '--write_pdf_output', 'false',
                '--output_path', out], capture_output=True, text=True)
            if r.returncode: sys.exit(f'{out}: {r.stdout[-400:]} {r.stderr[-400:]}')
        vel = next(f for f in os.listdir(out) if f.endswith('_vel.asc')); ang = vel.replace('_vel', '_ang')
        def sample(path):
            ds = gdal.Open(os.path.join(out, path)); a = ds.GetRasterBand(1).ReadAsArray().astype(float); g = ds.GetGeoTransform()
            res = []
            for x, y in pts:
                fx, fy = (x - g[0]) / g[1] - .5, (y - g[3]) / g[5] - .5
                i, j = int(np.clip(np.floor(fx), 0, a.shape[1] - 2)), int(np.clip(np.floor(fy), 0, a.shape[0] - 2))
                ax, ay = np.clip(fx - i, 0, 1), np.clip(fy - j, 0, 1)
                res.append((i, j, ax, ay, a))
            return res
        sv, sa = sample(vel), sample(ang)
        for (i, j, ax, ay, a), (_, _, _, _, b) in zip(sv, sa):
            # interpolate as vectors, not angles
            acc_u = acc_v = 0.0
            for di, dj, wt in ((0, 0, (1 - ax) * (1 - ay)), (1, 0, ax * (1 - ay)), (0, 1, (1 - ax) * ay), (1, 1, ax * ay)):
                s, d = a[j + dj, i + di], math.radians(b[j + dj, i + di])
                acc_u += wt * -s * math.sin(d); acc_v += wt * s * math.cos(d)
            U.append(round(acc_u, 1)); V.append(round(acc_v, 1))
        inputs.append({'time': t, 'height_m': h, 'speed_kt': round(spd, 1), 'from_deg': round(frm)})
    print(t, flush=True)
scene['wind_terrain'] = {'model': 'WindNinja (mass-conserving, firelab/windninja), initialised per hour and height with the ICON-D2 domain-average wind',
    'commit': subprocess.run(['git', '-C', 'windninja', 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip(),
    'mesh_m': 150, 'vegetation': 'trees (one class for the whole domain)', 'dem': 'Terrain Tiles (terrarium z13) warped to UTM 32N, 60 m',
    'times': times, 'levels_m': lv, 'nx': NXS, 'ny': NYS, 'lon': w['lon'], 'lat': w['lat'],
    'note': 'u east, v south in kt; grid row 0 = south latitude', 'u': U, 'v': V, 'inputs': inputs}
json.dump(scene, open(SCENE, 'w'), separators=(',', ':'))
print('done', len(U), os.path.getsize(SCENE))
