# Downloads Overture Maps buildings for the scene bounds (anonymous S3, pyarrow). Writes buildings.parquet in the current folder.
import pyarrow.dataset as ds, pyarrow.fs as fs, pyarrow.compute as pc, pyarrow.parquet as pq, time
t=time.time()
s3=fs.S3FileSystem(anonymous=True, region='us-west-2')
d=ds.dataset('overturemaps-us-west-2/release/2026-11-18.0/theme=buildings/type=building/', filesystem=s3, format='parquet')
print('files', len(d.files), time.time()-t, flush=True)
f=(pc.field('bbox','xmin')>8.40)&(pc.field('bbox','xmax')<8.74)&(pc.field('bbox','ymin')>49.955)&(pc.field('bbox','ymax')<50.105)
tb=d.to_table(columns=['id','height','num_floors','class','subtype','names','sources','geometry','bbox'], filter=f)
print(tb.num_rows, time.time()-t)
pq.write_table(tb, 'buildings.parquet')
