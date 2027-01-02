"""Download one ICON-D2 run from DWD Open Data (new layout weather/nwp/v1/m/icon-d2/p). Usage: fetch.py RUN OUTDIR"""
import sys, os, ssl, time, urllib.request, concurrent.futures as cf
RUN, OUT = sys.argv[1], sys.argv[2]
B = 'https://opendata.dwd.de/weather/nwp/v1/m/icon-d2/p'
R = RUN.replace(':', '%3A')
ctx = ssl.create_default_context(cafile='/root/.ccr/ca-bundle.crt')
SURF = ['TOT_PREC', 'SNOW_GSP', 'SNOW_CON', 'RAIN_GSP', 'RAIN_CON', 'CLCL', 'CLCM', 'CLCH', 'CLCT', 'CEILING', 'VMAX_10M', 'T_2M', 'HZEROCL', 'WW', 'LPI', 'U_10M', 'V_10M']
jobs = [(f'{B}/CLAT/r/{R}/s/PT000H00M.grib2', 'CLAT.grib2'), (f'{B}/CLON/r/{R}/s/PT000H00M.grib2', 'CLON.grib2')]
jobs += [(f'{B}/HHL/lvt1/150/lv1/{L}/r/{R}/s/PT000H00M.grib2', f'HHL_{L}.grib2') for L in range(58, 67)]
for h in range(0, 25):
    s = f'PT{h:03d}H00M.grib2'
    jobs += [(f'{B}/{v}/r/{R}/s/{s}', f'{v}_{h:02d}.grib2') for v in SURF if not (h == 0 and v in ('WW', 'VMAX_10M', 'LPI'))]
    jobs += [(f'{B}/{c}/lvt1/150/lv1/{L}/r/{R}/s/{s}', f'{c}_{L}_{h:02d}.grib2') for c in ('U', 'V') for L in range(59, 66)]
def get(job):
    url, name = job; path = os.path.join(OUT, name)
    if os.path.exists(path) and os.path.getsize(path) > 0: return name, 'cached'
    for k in range(8):
        try:
            data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'fra3d-prototype'}), timeout=90, context=ctx).read()
            open(path + '.part', 'wb').write(data); os.replace(path + '.part', path); return name, len(data)
        except urllib.error.HTTPError as e:
            if e.code == 404: return name, '404'
            time.sleep(1 + k)
        except Exception:
            time.sleep(1 + k)
    return name, 'failed'
res = list(cf.ThreadPoolExecutor(6).map(get, jobs))
bad = [r for r in res if r[1] in ('404', 'failed')]
print('files', len(res), 'bad', len(bad), bad[:10])
