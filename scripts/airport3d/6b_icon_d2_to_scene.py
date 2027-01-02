"""ICON-D2 native grid → scene grid. Usage: process.py RAWDIR RUN scene_in.json scene_out.json"""
import sys, os, json, math, datetime
import numpy as np, eccodes
RAW, RUN, SIN, SOUT = sys.argv[1:5]
s = json.load(open(SIN)); LON0, LON1 = s['bounds']['lon']; LAT0, LAT1 = s['bounds']['lat']
NX, NY = 9, 8
def read(name):
    with open(os.path.join(RAW, name), 'rb') as f:
        h = eccodes.codes_grib_new_from_file(f)
        v = eccodes.codes_get_values(h).astype(np.float64)
        miss = eccodes.codes_get(h, 'missingValue') if eccodes.codes_is_defined(h, 'missingValue') else None
        eccodes.codes_release(h)
    if miss is not None: v[v == miss] = np.nan
    return v
clat, clon = read('CLAT.grib2'), read('CLON.grib2')
if np.nanmax(np.abs(clat)) < 4: clat, clon = np.degrees(clat), np.degrees(clon)
sel = np.nonzero((clon > LON0 - .08) & (clon < LON1 + .08) & (clat > LAT0 - .06) & (clat < LAT1 + .06))[0]
tlon = np.tile(np.linspace(LON0, LON1, NX), NY); tlat = np.repeat(np.linspace(LAT0, LAT1, NY), NX)   # row 0 = south
kx = math.cos(math.radians((LAT0 + LAT1) / 2))
d = np.hypot((clon[sel][None, :] - tlon[:, None]) * kx, clat[sel][None, :] - tlat[:, None])
nn = np.argsort(d, axis=1)[:, :4]; w = 1 / np.maximum(np.take_along_axis(d, nn, 1), 1e-4) ** 2; w /= w.sum(1, keepdims=True)
idx = sel[nn]
def grid(v): return (v[idx] * w).sum(1)
print('cells in box', len(sel))
hhl = {L: read(f'HHL_{L}.grib2') for L in range(58, 67)}
ground = hhl[66]
full = {L: (hhl[L] + hhl[L + 1]) / 2 - ground for L in range(59, 66)}   # full-level heights above ground
print('model level heights AGL at FRA', {L: round(float(grid(full[L])[NX * 4 + 4])) for L in full})
lv = [10, 80, 120, 180]; KT = 1.943844
t0 = datetime.datetime.strptime(RUN, '%Y-%m-%dT%H:%M')
times, U, V = [], [], []
W = {k: [] for k in ('precip_mmh', 'snow_mmh', 'clcl', 'clcm', 'clch', 'clct', 'ceiling_m', 'gust_kt', 't2m_c', 'hzerocl_m', 'ww', 'lpi')}
prev = {}
gnd = grid(ground)
for h in range(25):
    times.append((t0 + datetime.timedelta(hours=h)).strftime('%Y-%m-%dT%H:%MZ'))
    u10, v10 = read(f'U_10M_{h:02d}.grib2'), read(f'V_10M_{h:02d}.grib2')
    us = {L: read(f'U_{L}_{h:02d}.grib2') for L in range(59, 66)}; vs = {L: read(f'V_{L}_{h:02d}.grib2') for L in range(59, 66)}
    zs = np.array([full[L] for L in range(65, 58, -1)])                 # ascending height
    ua = np.array([us[L] for L in range(65, 58, -1)]); va = np.array([vs[L] for L in range(65, 58, -1)])
    for a in lv:
        if a == 10: uu, vv = u10, v10
        else:
            k = np.clip((zs < a).sum(0) - 1, 0, len(zs) - 2); c = np.arange(zs.shape[1])
            z0, z1 = zs[k, c], zs[k + 1, c]; t = np.clip((a - z0) / (z1 - z0), 0, 1)
            uu = ua[k, c] * (1 - t) + ua[k + 1, c] * t; vv = va[k, c] * (1 - t) + va[k + 1, c] * t
        U += np.round(grid(uu) * KT, 1).tolist(); V += np.round(-grid(vv) * KT, 1).tolist()   # v south
    acc = {k: read(f'{k}_{h:02d}.grib2') for k in ('TOT_PREC', 'SNOW_GSP', 'SNOW_CON')}
    tp = grid(acc['TOT_PREC']); sn = grid(acc['SNOW_GSP'] + acc['SNOW_CON'])
    W['precip_mmh'] += np.round(np.maximum(0, tp - prev.get('tp', tp)), 2).tolist()
    W['snow_mmh'] += np.round(np.maximum(0, sn - prev.get('sn', sn)), 2).tolist()
    prev = {'tp': tp, 'sn': sn}
    for k, f in (('clcl', 'CLCL'), ('clcm', 'CLCM'), ('clch', 'CLCH'), ('clct', 'CLCT')): W[k] += np.round(grid(read(f'{f}_{h:02d}.grib2'))).astype(int).tolist()
    ce = read(f'CEILING_{h:02d}.grib2')
    W['ceiling_m'] += [None if not np.isfinite(x) or x > 15000 else int(round(x)) for x in grid(ce)]
    W['t2m_c'] += np.round(grid(read(f'T_2M_{h:02d}.grib2')) - 273.15, 1).tolist()
    W['hzerocl_m'] += [None if not np.isfinite(x) or x < 0 else int(round(x)) for x in grid(read(f'HZEROCL_{h:02d}.grib2'))]
    if h == 0:
        for k in ('gust_kt', 'ww', 'lpi'): W[k] += [None] * (NX * NY)
    else:
        W['gust_kt'] += np.round(grid(read(f'VMAX_10M_{h:02d}.grib2')) * KT).astype(int).tolist()
        ww = read(f'WW_{h:02d}.grib2'); W['ww'] += [int(ww[i][np.argmax(wi)]) for i, wi in zip(idx, w)]   # code of the nearest cell, not averaged
        W['lpi'] += np.round(grid(read(f'LPI_{h:02d}.grib2')), 1).tolist()
fetched = datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ')
s['wind'] = {'model': 'DWD ICON-D2 (DWD Open Data, native grid, 2.2 km)', 'run': RUN + 'Z', 'fetched_at': fetched, 'times': times, 'levels_m': lv, 'nx': NX, 'ny': NY,
             'lon': [LON0, LON1], 'lat': [LAT0, LAT1], 'note': f'u east, v south in kt; row 0 = south latitude {LAT0}; 10 m from U_10M/V_10M, higher levels interpolated between model levels 59-65 using HHL', 'u': U, 'v': V}
s['weather'] = {'model': s['wind']['model'], 'run': RUN + 'Z', 'fetched_at': fetched, 'times': times, 'nx': NX, 'ny': NY, 'lon': [LON0, LON1], 'lat': [LAT0, LAT1],
                'units': {'precip_mmh': 'mm in the hour ending at the time (TOT_PREC difference)', 'snow_mmh': 'mm water equivalent of snow in that hour (SNOW_GSP+SNOW_CON)',
                          'clcl': '% low cloud', 'clcm': '% mid cloud', 'clch': '% high cloud', 'clct': '% total cloud', 'ceiling_m': 'CEILING, m above mean sea level; null = none',
                          'gust_kt': 'VMAX_10M, max gust in the past hour, kt', 't2m_c': '°C at 2 m', 'hzerocl_m': 'freezing level, m above mean sea level', 'ww': 'WMO present-weather code of the model', 'lpi': 'lightning potential index, J/kg'},
                'note': 'forecast fields; not observations', **W}
s.pop('wind_terrain', None)
json.dump(s, open(SOUT, 'w'), separators=(',', ':'))
c = NX * 4 + 4
for h in range(0, 25, 3):
    o = h * NX * NY + c
    print(times[h], 'P', W['precip_mmh'][o], 'S', W['snow_mmh'][o], 'low', W['clcl'][o], 'ceil', W['ceiling_m'][o], 'gust', W['gust_kt'][o], 'T', W['t2m_c'][o], 'H0', W['hzerocl_m'][o], 'ww', W['ww'][o],
          'wind10', U[(h * 4) * NX * NY + c], V[(h * 4) * NX * NY + c])
print('ground m at FRA', round(float(gnd[c])))
