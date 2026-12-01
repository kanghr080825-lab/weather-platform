"""Build all available summer lightning histories; no radar or future inputs."""
from pathlib import Path
import argparse,zipfile,gzip,json,hashlib,calendar
import numpy as np
import pandas as pd

BOUNDS=[122.,134.,31.,41.];SIZE=128

def distance(lat,lon,alat,alon):
 a,b,c,d=map(np.radians,[lat,lon,alat,alon])
 return 6371.0088*2*np.arcsin(np.sqrt(np.clip(np.sin((a-c)/2)**2+np.cos(a)*np.cos(c)*np.sin((b-d)/2)**2,0,1)))

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--sources',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
 a.output.mkdir(exist_ok=True,parents=True)
 airports=json.loads((Path(__file__).parent/'airports.json').read_text(encoding='utf-8'))
 assert len(airports['airports'])==21
 records=[]
 for year in range(2016,2026):
  path=a.sources/f'lightning_{year}_verified.zip'
  with zipfile.ZipFile(path) as z:
   ns=[n for n in z.namelist() if n.endswith('events_candidates.csv.gz')];assert len(ns)==1
   with gzip.open(z.open(ns[0]),'rt',encoding='utf-8-sig') as f:df=pd.read_csv(f)
   rawdays={Path(n).name[:8] for n in z.namelist() if n.endswith('.txt.gz')}
  required={'source_id','time_kst','latitude','longitude'};assert required<=set(df.columns)
  original=len(df);df=df.drop_duplicates()
  ts=pd.to_datetime(df.time_kst,utc=True,format='ISO8601').dt.tz_convert('Asia/Seoul').dt.tz_localize(None)
  assert ts.notna().all() and (ts.dt.year==year).all() and ts.dt.month.isin([6,7,8]).all()
  assert np.isfinite(df[['latitude','longitude']].to_numpy()).all()
  assert df.latitude.between(-90,90).all() and df.longitude.between(-180,180).all()
  start=pd.Timestamp(year=year,month=6,day=1);end=pd.Timestamp(year=year,month=9,day=1)
  n=int((end-start).total_seconds()/600);assert n==92*144
  # Bin k represents (start+k*10min, start+(k+1)*10min].
  tick=np.ceil((ts-start).dt.total_seconds().to_numpy()/600).astype(np.int64)-1
  inseason=(tick>=0)&(tick<n)
  days=ts.dt.strftime('%Y%m%d');covered=set(days.unique())&rawdays
  all_days=pd.date_range(start,end-pd.Timedelta(days=1),freq='D').strftime('%Y%m%d')
  known=np.repeat(np.array([d in covered for d in all_days]),144)
  # Empty/missing source days stay unknown, never silently label as no lightning.
  lat=df.latitude.to_numpy();lon=df.longitude.to_numpy();west,east,south,north=BOUNDS
  region=inseason&(lon>=west)&(lon<east)&(lat>=south)&(lat<north)
  x=((lon[region]-west)/(east-west)*SIZE).astype(int);y=((lat[region]-south)/(north-south)*SIZE).astype(int)
  flat=tick[region]*SIZE*SIZE+y*SIZE+x;idx,cnt=np.unique(flat,return_counts=True)
  grid=np.zeros(n*SIZE*SIZE,dtype=np.uint8);grid[idx]=np.minimum(cnt,255).astype(np.uint8);grid=grid.reshape(n,SIZE,SIZE)
  acount=np.zeros((n,21),dtype=np.uint32)
  for j,airport in enumerate(airports['airports']):
   mask=inseason&(distance(lat,lon,airport['latitude'],airport['longitude'])<=50)
   acount[:,j]=np.bincount(tick[mask],minlength=n).astype(np.uint32)
  dest=a.output/f'summer_{year}.npz'
  np.savez_compressed(dest,grid=grid,airport_counts=acount,known=known)
  rec=dict(year=year,source_file=path.name,source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),source_rows=original,unique_rows=len(df),grid_region_rows=int(region.sum()),outside_grid_or_boundary_rows=int((~region).sum()),source_days=len(rawdays),unknown_days=[d for d in all_days if d not in covered],input_count_clipped_cells=int((cnt>255).sum()),prepared_sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),prepared_bytes=dest.stat().st_size)
  records.append(rec);print('PREPARED',year,len(df),'events',dest.stat().st_size,'bytes',flush=True)
 manifest=dict(version='lightning-history-unet-10summer-v1',years=list(range(2016,2026)),months=[6,7,8],timezone='Asia/Seoul',bin_minutes=10,bin_rule='(t,t+10min], input last six completed bins; hourly forecast origins; future cumulative 30/60/120/180min',bounds_lonlat=BOUNDS,grid_size=SIZE,airport_radius_km=50,airports=airports['airports'],records=records,split=dict(train=list(range(2016,2024)),validation_earlystop='2024-06',validation_calibration='2024-07',validation_selection='2024-08',test=[2025]),limitations=['All retained source observation types; not confirmed cloud-to-ground only.','All valid summer records inspected; only configured Korea grid used as spatial input, out-of-domain counts audited.','Airport ground truth uses exact event-to-airport haversine <=50km, not grid-center approximation.','Missing/empty source days remain unknown.','New lightning-history-only spatial U-Net; not previous radar-observation fusion or 75:25 legacy blend.','2025 held out from fitting; four 2025 days were inspected in earlier experiments, so not fully blind.'])
 (a.output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
 print('ALL_PREPARED',flush=True)

if __name__=='__main__':main()
