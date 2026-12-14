import math, os, urllib.request, numpy as np
from PIL import Image
from osgeo import gdal, osr
LON0,LON1,LAT0,LAT1 = 8.36, 8.78, 49.935, 50.125
Z=13
def merc(lon,lat,z):
    n=256*2**z; s=math.sin(math.radians(lat)); return (lon+180)/360*n,(0.5-math.log((1+s)/(1-s))/(4*math.pi))*n
x0,y0=merc(LON0,LAT1,Z); x1,y1=merc(LON1,LAT0,Z)
tx=range(int(x0//256),int(x1//256)+1); ty=range(int(y0//256),int(y1//256)+1)
img=Image.new('RGB',(len(tx)*256,len(ty)*256))
for x in tx:
    for y in ty:
        p=f'../fra3d/tiles/dem_{Z}_{x}_{y}'
        if not os.path.exists(p):
            open(p,'wb').write(urllib.request.urlopen(urllib.request.Request(f'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{Z}/{x}/{y}.png',headers={'User-Agent':'map-design-mockup'}),timeout=40).read())
        img.paste(Image.open(p).convert('RGB'),((x-tx[0])*256,(y-ty[0])*256))
a=np.asarray(img).astype(np.float64); h=(a[...,0]*256+a[...,1]+a[...,2]/256-32768).astype(np.float32)
R=6378137.0; res=2*math.pi*R/(256*2**Z)
ds=gdal.GetDriverByName('GTiff').Create('dem3857.tif',h.shape[1],h.shape[0],1,gdal.GDT_Float32)
ds.SetGeoTransform((tx[0]*256*res-math.pi*R,res,0,math.pi*R-ty[0]*256*res,0,-res)); sr=osr.SpatialReference(); sr.ImportFromEPSG(3857); ds.SetProjection(sr.ExportToWkt()); ds.GetRasterBand(1).WriteArray(h); ds=None
print('mosaic',h.shape,'res m',round(res,1))
