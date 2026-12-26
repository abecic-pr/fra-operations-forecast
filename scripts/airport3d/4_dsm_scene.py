# Replaces the scene terrain with the Copernicus DEM GLO-30 DSM (30 m) and derives terminal heights.
# Run with /usr/bin/python3.12 (GDAL) in a folder holding scene-before-dsm.json and dsm.vrt (GLO-30 tiles N49/N50 E008).
import json, math, base64, numpy as np
from osgeo import gdal
gdal.UseExceptions()
s = json.load(open('scene-before-dsm.json'))
LON0, LON1 = s['bounds']['lon']; LAT0, LAT1 = s['bounds']['lat']; W, H = s['extent_m']
ds = gdal.Open('dsm.vrt'); a = ds.GetRasterBand(1).ReadAsArray().astype(np.float64); g = ds.GetGeoTransform()
def merc_y(lat): s_ = math.sin(math.radians(lat)); return math.log((1 + s_) / (1 - s_)) / 2
def inv_y(m): return math.degrees(2 * math.atan(math.exp(m)) - math.pi / 2)
def sample(lon, lat):
    fx = (lon - g[0]) / g[1] - .5; fy = (lat - g[3]) / g[5] - .5
    i = np.clip(np.floor(fx).astype(int), 0, a.shape[1] - 2); j = np.clip(np.floor(fy).astype(int), 0, a.shape[0] - 2)
    ax = np.clip(fx - i, 0, 1); ay = np.clip(fy - j, 0, 1)
    return (a[j, i] * (1 - ax) + a[j, i + 1] * ax) * (1 - ay) + (a[j + 1, i] * (1 - ax) + a[j + 1, i + 1] * ax) * ay
RES = 30.0
NX = int(round(W / RES)) + 1; NY = int(round(H / RES)) + 1
lon = np.linspace(LON0, LON1, NX)
my0, my1 = merc_y(LAT1), merc_y(LAT0)               # row 0 = north (local z = -H/2)
lat = np.array([inv_y(my0 + (my1 - my0) * k / (NY - 1)) for k in range(NY)])
LO, LA = np.meshgrid(lon, lat)
h = sample(LO, LA)
print('grid', NX, NY, 'heights', h.min().round(1), h.max().round(1))
q = np.round((h - 60) * 10).astype('<u2')
s['grid'] = [NX, NY]; s['height_base_m'] = 60; s['height_dm_b64'] = base64.b64encode(q.tobytes()).decode()
s['sources']['terrain'] = ('Copernicus DEM GLO-30 (DSM: ground plus forest canopy and buildings), 30 m; '
    '© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA')
# terminal heights from the DSM: 90th percentile inside the outline minus the 10th percentile around it
def to_lonlat(x, z):   # local metres → lon/lat (same linear mapping the artboard uses)
    return LON0 + (x / W + .5) * (LON1 - LON0), LAT0 + (.5 - z / H) * (LAT1 - LAT0)
def contains(ring, px, pz):
    inside = np.zeros(px.shape, bool); n = len(ring)
    for k in range(n):
        (x1, z1), (x2, z2) = ring[k], ring[(k + 1) % n]
        cross = ((z1 > pz) != (z2 > pz)) & (px < (x2 - x1) * (pz - z1) / np.where(z2 == z1, 1e-9, z2 - z1) + x1)
        inside ^= cross
    return inside
for t in s['terminals']:
    ring = np.array(t['ring']); xs, zs = ring[:, 0], ring[:, 1]
    gx, gz = np.meshgrid(np.arange(xs.min() - 120, xs.max() + 120, 10), np.arange(zs.min() - 120, zs.max() + 120, 10))
    inside = contains(ring, gx, gz)
    lo, la = to_lonlat(gx, gz); v = sample(lo, la)
    if inside.sum() < 4: t['height_m'] = None; continue
    roof, ground = np.percentile(v[inside], 90), np.percentile(v[~inside], 10)
    t['height_m'] = round(float(np.clip(roof - ground, 6, 60)), 1); t['ground_m'] = round(float(ground), 1)
print('terminal heights', sorted([t['height_m'] for t in s['terminals'] if t['height_m']]))
json.dump(s, open('scene.json', 'w'), separators=(',', ':'))
import os; print('scene', os.path.getsize('scene.json'))
