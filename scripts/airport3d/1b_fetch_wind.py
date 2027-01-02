# ICON-D2 wind via Open-Meteo for the scene grid (9 x 8 points, 10/80/120/180 m, 25 hours); adds "wind" to scene.json.
import json, math, urllib.request, datetime
s = json.load(open('scene.json'))
LON0, LON1 = s['bounds']['lon']; LAT0, LAT1 = s['bounds']['lat']; NX, NY = 9, 8
lats = [LAT0 + (LAT1 - LAT0) * j / (NY - 1) for j in range(NY) for i in range(NX)]   # row 0 = south
lons = [LON0 + (LON1 - LON0) * i / (NX - 1) for j in range(NY) for i in range(NX)]
lv = [10, 80, 120, 180]; v = ','.join(f'wind_speed_{h}m,wind_direction_{h}m' for h in lv)
url = (f'https://api.open-meteo.com/v1/forecast?latitude={",".join(f"{a:.4f}" for a in lats)}&longitude={",".join(f"{a:.4f}" for a in lons)}'
       f'&hourly={v}&models=icon_d2&wind_speed_unit=kn&timezone=UTC&past_hours=1&forecast_hours=24')
d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'map-design-mockup'}), timeout=60))
json.dump(d, open('wind-raw.json', 'w'))
times = [t + 'Z' for t in d[0]['hourly']['time']]; U = []; V = []
for ti in range(len(times)):
    for h in lv:
        for p in d:
            sp = p['hourly'][f'wind_speed_{h}m'][ti]; di = p['hourly'][f'wind_direction_{h}m'][ti]
            r = math.radians(di); U.append(round(-sp * math.sin(r), 1)); V.append(round(sp * math.cos(r), 1))  # u east, v south
s['wind'] = {'model': 'DWD ICON-D2 via Open-Meteo (2.2 km)', 'fetched_at': datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ'), 'times': times,
             'levels_m': lv, 'nx': NX, 'ny': NY, 'lon': [LON0, LON1], 'lat': [LAT0, LAT1], 'note': f'u east, v south in kt; grid row 0 = south latitude {LAT0}', 'u': U, 'v': V}
json.dump(s, open('scene.json', 'w'), separators=(',', ':'))
print(len(d), times[0], times[-1], len(U), None in U)
