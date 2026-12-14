import math, os, io, json, base64, urllib.request, concurrent.futures as cf
import numpy as np
from PIL import Image
LON0,LON1,LAT0,LAT1 = 8.40, 8.74, 49.955, 50.105
def merc(lon,lat,z):
    n=256*2**z; s=math.sin(math.radians(lat))
    return (lon+180)/360*n, (0.5-math.log((1+s)/(1-s))/(4*math.pi))*n
def fetch(url,path):
    if not os.path.exists(path):
        req=urllib.request.Request(url,headers={'User-Agent':'map-design-mockup'})
        open(path,'wb').write(urllib.request.urlopen(req,timeout=40).read())
    return path
def mosaic(z,url,ext,mode):
    x0,y0=merc(LON0,LAT1,z); x1,y1=merc(LON1,LAT0,z)
    tx=range(int(x0//256),int(x1//256)+1); ty=range(int(y0//256),int(y1//256)+1)
    img=Image.new(mode,(len(tx)*256,len(ty)*256))
    jobs=[(x,y) for x in tx for y in ty]
    with cf.ThreadPoolExecutor(8) as ex:
        for (x,y),p in zip(jobs, ex.map(lambda t: fetch(url.format(z=z,x=t[0],y=t[1]),f'tiles/{ext}_{z}_{t[0]}_{t[1]}'), jobs)):
            img.paste(Image.open(p).convert(mode),((x-tx[0])*256,(y-ty[0])*256))
    box=(round(x0-tx[0]*256),round(y0-ty[0]*256),round(x1-tx[0]*256),round(y1-ty[0]*256))
    return img.crop(box), len(jobs)
sat,n1=mosaic(14,'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}','sat','RGB')
dem,n2=mosaic(13,'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png','dem','RGB')
print('tiles',n1,n2,'sat',sat.size,'dem',dem.size)
sat=sat.resize((4096, round(4096*sat.size[1]/sat.size[0])),Image.LANCZOS)
sat.save('fra3d-sat.jpg',quality=80)
a=np.asarray(dem).astype(np.float64); h=a[...,0]*256+a[...,1]+a[...,2]/256-32768
# metric extent (z14 web-mercator pixels × metres per pixel at the centre latitude)
latc=(LAT0+LAT1)/2; mpp=156543.03392*math.cos(math.radians(latc))/2**14
x0,y0=merc(LON0,LAT1,14); x1,y1=merc(LON1,LAT0,14)
W,H=(x1-x0)*mpp,(y1-y0)*mpp
NX=241; NY=round(NX*H/W)+1
hi=Image.fromarray(h.astype(np.float32)).resize((NX,NY),Image.BILINEAR)
g=np.asarray(hi)
print('extent m',round(W),round(H),'grid',NX,NY,'height',g.min().round(1),g.max().round(1))
def local(lon,lat):
    x,y=merc(lon,lat,14); return round((x-x0)*mpp-W/2,1), round((y-y0)*mpp-H/2,1)
geo=json.load(open('/home/user/fra-operations-forecast/public/data/frankfurt-airport.geojson'))
runways=[];terminals=[]
for f in geo['features']:
    p=f['properties']; t=f['geometry']
    if p.get('aeroway')=='runway': runways.append({'ref':p.get('ref'),'pts':[local(*c) for c in t['coordinates']]})
    if p.get('aeroway')=='terminal' and t['type']=='Polygon': terminals.append({'name':p.get('name'),'ring':[local(*c) for c in t['coordinates'][0]]})
q=np.round((g-60)*10).astype('<u2')  # decimetres above 60 m
json.dump({'extent_m':[round(W,1),round(H,1)],'grid':[NX,NY],'height_base_m':60,'height_dm_b64':base64.b64encode(q.tobytes()).decode(),
           'bounds':{'lon':[LON0,LON1],'lat':[LAT0,LAT1]},'runways':runways,'terminals':terminals,
           'sources':{'terrain':'Mapzen/Tilezen Terrain Tiles on AWS Open Data (terrarium, z13; mostly SRTM/EU-DEM)','imagery':'Esri World Imagery (z14)','airport':'OpenStreetMap contributors (ODbL)'}},open('scene.json','w'))
print('scene.json',os.path.getsize('scene.json'),'sat',os.path.getsize('fra3d-sat.jpg'), 'runways',[r['ref'] for r in runways],'terminals',len(terminals))
