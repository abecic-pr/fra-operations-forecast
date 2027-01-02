"""Buildings and bare ground for the 3D artboard.
In: scene.json (30 m DSM grid), buildings.parquet (Overture Maps buildings, theme=buildings).
Out: scene.json with ground_dm_b64 (DSM, but bare ground under mapped buildings) and fra3d-buildings.json."""
import json, sys, math, base64, collections
import numpy as np, pyarrow.parquet as pq, shapely
from scipy import ndimage
scene_path, bld_path, out_scene, out_bld = sys.argv[1:5]
s = json.load(open(scene_path))
NX, NY = s['grid']; W, H = s['extent_m']; LON0, LON1 = s['bounds']['lon']; LAT0, LAT1 = s['bounds']['lat']
dsm = np.frombuffer(base64.b64decode(s['height_dm_b64']), '<u2').reshape(NY, NX) / 10 + s['height_base_m']
# bare ground estimate: grey opening over 450 m removes buildings and forest on this flat terrain, then smooth
dtm = ndimage.gaussian_filter(ndimage.grey_opening(dsm, size=(15, 15)), 2)
dtm = np.minimum(dtm, dsm)
# local metres, same linear mapping as the artboard (x east, z south, origin at the centre)
def to_local(lon, lat): return ((lon - LON0) / (LON1 - LON0) - .5) * W, (.5 - (lat - LAT0) / (LAT1 - LAT0)) * H
def grid_ij(x, z): return (x / W + .5) * (NX - 1), (z / H + .5) * (NY - 1)
def bil(a, x, z):
    fi, fj = grid_ij(x, z); i = np.clip(np.floor(fi).astype(int), 0, NX - 2); j = np.clip(np.floor(fj).astype(int), 0, NY - 2)
    u = np.clip(fi - i, 0, 1); v = np.clip(fj - j, 0, 1)
    return (a[j, i] * (1 - u) + a[j, i + 1] * u) * (1 - v) + (a[j + 1, i] * (1 - u) + a[j + 1, i + 1] * u) * v
t = pq.read_table(bld_path, columns=['id', 'height', 'num_floors', 'class', 'geometry'])
geoms = shapely.from_wkb(t['geometry'].to_pylist())
geoms = shapely.transform(geoms, lambda c: np.column_stack(to_local(c[:, 0], c[:, 1])))
area = shapely.area(geoms)
cx, cz = to_local(8.556, 50.033)
cen = shapely.centroid(geoms); gx, gz = shapely.get_x(cen), shapely.get_y(cen)
near = np.hypot(gx - cx, gz - cz) < 4500
keep = (area >= 200) | (near & (area >= 80))
heights = t['height'].to_pylist(); floors = t['num_floors'].to_pylist(); cls = t['class'].to_pylist()
DEFAULT = {'garage': 3, 'garages': 3, 'carport': 3, 'shed': 3, 'hut': 3, 'roof': 5, 'greenhouse': 4, 'house': 8, 'detached': 8,
           'semidetached_house': 8, 'terrace': 9, 'residential': 10, 'apartments': 13, 'industrial': 10, 'warehouse': 11,
           'commercial': 11, 'office': 15, 'retail': 8, 'school': 11, 'hotel': 18, 'church': 15, 'service': 5, 'kindergarten': 6, 'hangar': 18}
# canopy/building surface above ground, sampled every ~10 m inside each footprint
ndsm = dsm - dtm
basis = collections.Counter(); out = []; mask = np.zeros((NY, NX), bool)
for k in np.nonzero(keep)[0]:
    g = geoms[k]
    if g.geom_type == 'MultiPolygon': g = max(g.geoms, key=lambda p: p.area)
    g = shapely.simplify(g, 1.5)
    if g.is_empty or g.geom_type != 'Polygon': continue
    ring = np.asarray(g.exterior.coords)[:-1]
    if len(ring) < 3 or len(ring) > 60: continue
    x0, z0, x1, z1 = g.bounds
    xs, zs = np.meshgrid(np.arange(x0 + 5, x1, 10), np.arange(z0 + 5, z1, 10))
    pts = shapely.points(xs.ravel(), zs.ravel()); ins = shapely.contains(g, pts) if len(pts) else np.zeros(0, bool)
    px, pz = (xs.ravel()[ins], zs.ravel()[ins]) if ins.any() else (np.array([gx[k]]), np.array([gz[k]]))
    base = float(np.median(bil(dtm, px, pz)))
    h = heights[k]; b = 'mapped'
    if not h and floors[k]: h = floors[k] * 3.2 + 1; b = 'floors'
    if not h and area[k] >= 300:
        d = float(np.percentile(bil(ndsm, px, pz), 90))
        if d >= 4: h = min(d, 120); b = 'surface model'
    if not h: h = DEFAULT.get(cls[k], 12 if area[k] > 2000 else 7); b = 'class default' if cls[k] in DEFAULT else 'estimate'
    basis[b] += 1
    fi, fj = grid_ij(px, pz); mask[np.clip(np.round(fj).astype(int), 0, NY - 1), np.clip(np.round(fi).astype(int), 0, NX - 1)] = True
    q = np.round(ring).astype(int)
    out.append((len(q), int(round(min(h, 300) * 10)), int(round(base * 10)), q, float(area[k])))
# ground for drawing: the surface model, but bare ground under mapped buildings so they do not sit on their own bump
mask = ndimage.binary_dilation(mask, iterations=1)
ground = np.where(mask, dtm, dsm)
s['height_dm_b64'] = base64.b64encode(np.round((ground - s['height_base_m']) * 10).astype('<u2').tobytes()).decode()
s['ground_note'] = 'Copernicus GLO-30 surface model; under mapped buildings replaced by a bare-ground estimate (grey opening, 450 m)'
json.dump(s, open(out_scene, 'w'), separators=(',', ':'))
out.sort(key=lambda r: -r[4])  # biggest first: the artboard can draw a prefix while the view moves
stream = []
for n, hdm, bdm, q, _ in out: stream += [n, hdm, bdm] + q.ravel().tolist()
arr = np.array(stream, '<i2'); assert np.abs(np.array(stream)).max() < 32767
json.dump({'schema': 'fra3d-buildings-0.1', 'count': len(out), 'units': 'int16 stream: n, height dm, base dm (above sea level), then n x,z in local metres (x east, z south)',
           'height_basis': dict(basis), 'source': 'Overture Maps Foundation buildings, release 2026-11-18.0 (OpenStreetMap contributors, ODbL; Microsoft ML Buildings)',
           'data_b64': base64.b64encode(arr.tobytes()).decode()}, open(out_bld, 'w'), separators=(',', ':'))
print(len(out), dict(basis), 'stream bytes', arr.nbytes, 'mask cells', mask.sum())
