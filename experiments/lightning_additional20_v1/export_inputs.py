# BEGIN: jeraldinekr-max additional20 isolated input export
"""Export trusted existing data into new experiment assets; never change originals."""
import gzip,hashlib,json,pathlib,sys,zipfile
import numpy as np
import pandas as pd
from netCDF4 import Dataset
from sklearn.neighbors import BallTree

HERE=pathlib.Path(__file__).parent
SOURCE=pathlib.Path(sys.argv[1]);REVIEW=pathlib.Path(sys.argv[2]);GEO=pathlib.Path(sys.argv[3])
selected=json.loads((HERE/'selected20.json').read_text())
dates=[r['date'] for r in selected['dates']]
old=pd.read_parquet(SOURCE/'lightning_ranges6_learning.parquet')
old.to_parquet(HERE/'old-learning.parquet',index=False)
features=json.loads((HERE/'baseline-training-record.json').read_text())['features']
lgt=[c for c in features if c.startswith('lgt')]
common=['longitude','latitude','hour_sin','hour_cos','season_sin','season_cos']
d=pd.read_parquet(SOURCE/'benchmark.parquet',columns=['STN','time','year','upper_sites','y_lightning']+common+lgt)
d=d[d.time.dt.strftime('%Y-%m-%d').isin(dates)&d.time.dt.hour.between(2,23)].copy()
d=d[d[common+lgt].notna().all(axis=1)&(d.upper_sites>=3)&d.y_lightning.notna()].copy()
d=d.sort_values(['time','STN']).reset_index(drop=True)
d['date']=d.time.dt.strftime('%Y-%m-%d');d['ym']=d.time.dt.strftime('%Y%m')
for c in ['longitude','latitude']:d[c]=d[c].astype('float64').round(5)
pairs=d[['STN','longitude','latitude']].drop_duplicates().sort_values(['STN','longitude','latitude']).reset_index(drop=True)
pairs['geoid']=np.arange(len(pairs))
d=d.merge(pairs,on=['STN','longitude','latitude'],validate='many_to_one')
assert not d.duplicated(['time','STN']).any()
print('BASE',len(d),'rows',len(pairs),'coordinate pairs',flush=True)
source_hashes={}
targets=[f'{m}m_{band}' for m in (30,60) for band in ('0_30km','30_50km','within50km')]
y=np.zeros((len(d),6),dtype='int8');check10=np.zeros(len(d),dtype='int8')
for year in (2023,2024):
    path=REVIEW/f'lightning_{year}_verified.zip';source_hashes[str(year)]=hashlib.sha256(path.read_bytes()).hexdigest()
    with zipfile.ZipFile(path) as z:
        with z.open(f'{year}/events_candidates.csv.gz') as f:
            events=pd.read_csv(gzip.GzipFile(fileobj=f),usecols=['time_kst','longitude','latitude'])
    events['time']=pd.to_datetime(events.time_kst,utc=True,format='mixed').dt.tz_convert('Asia/Seoul').dt.tz_localize(None)
    events['ym']=events.time.dt.strftime('%Y%m')
    for ym,part in d[d.year==year].groupby('ym'):
        stations=part[['STN','geoid','latitude','longitude']].drop_duplicates().reset_index(drop=True)
        assert not stations.STN.duplicated().any()
        e=events[events.ym==ym]
        tree=BallTree(np.deg2rad(stations[['latitude','longitude']].to_numpy()),metric='haversine')
        pieces={int(g):[[],[],[]] for g in stations.geoid}
        for offset in range(0,len(e),50000):
            chunk=e.iloc[offset:offset+50000]
            near,dist=tree.query_radius(np.deg2rad(chunk[['latitude','longitude']].to_numpy()),r=50/6371.0088,return_distance=True)
            sizes=np.fromiter(map(len,near),dtype=int,count=len(chunk))
            if not sizes.sum():continue
            event_indices=np.repeat(np.arange(len(chunk)),sizes)
            site=np.concatenate(near);distance=np.concatenate(dist)*6371.0088
            timestamps=chunk.time.to_numpy(dtype='datetime64[ns]')[event_indices].astype('int64')
            for local,geoid in enumerate(stations.geoid):
                for band,mask in enumerate([distance<=10,(distance>10)&(distance<=30),distance>30]):
                    a=timestamps[(site==local)&mask]
                    if len(a):pieces[int(geoid)][band].append(a)
        for geoid,rows in part.groupby('geoid'):
            t=rows.time.to_numpy(dtype='datetime64[ns]').astype('int64');indices=rows.index.to_numpy()
            counts=np.zeros((len(rows),2,3),dtype='int32')
            for band,arrays in enumerate(pieces[int(geoid)]):
                times=np.sort(np.concatenate(arrays)) if arrays else np.array([],dtype='int64')
                left=np.searchsorted(times,t,side='right')
                for h,minutes in enumerate((30,60)):
                    counts[:,h,band]=np.searchsorted(times,t+minutes*60*10**9,side='right')-left
            for h in (0,1):
                y[indices,h*3]=(counts[:,h,:2].sum(axis=1)>0)
                y[indices,h*3+1]=(counts[:,h,2]>0)
                y[indices,h*3+2]=(counts[:,h,:].sum(axis=1)>0)
            check10[indices]=(counts[:,1,0]>0)
        print('LABELS',ym,len(part),flush=True)
assert np.array_equal(check10,d.y_lightning.to_numpy(dtype='int8')),'Independent raw label differs from existing verified1h10km cache'
assert np.array_equal(y[:,2],y[:,:2].any(axis=1)) and np.array_equal(y[:,5],y[:,3:5].any(axis=1))
assert np.all(y[:,:3]<=y[:,3:])
for j,target in enumerate(targets):d['y6_'+target]=y[:,j]
d.drop(columns=['upper_sites','y_lightning']+common[2:]).to_parquet(HERE/'additional-base-labels.parquet',index=False)
mapping=json.loads((GEO/'station_radar_10km_mapping.json').read_text())
geo_bytes=(GEO/'HSR_latlon.nc').read_bytes()
assert hashlib.sha256(geo_bytes).hexdigest()==mapping['source_coordinate_sha256']
lookup={(r['station'],round(r['longitude'],5),round(r['latitude'],5)):r for r in mapping['records']}
with Dataset('coords',memory=geo_bytes) as nc:lat=np.asarray(nc['lat'][:]);lon=np.asarray(nc['lon'][:])
assert lat.shape==lon.shape==(2881,2305)
all_rings={r:[] for r in (10,30,50)}
for row in pairs.to_dict('records'):
    point=lookup[(row['STN'],row['longitude'],row['latitude'])];cy,cx=point['nearest_row'],point['nearest_column']
    yy,xx=np.mgrid[max(0,cy-135):min(2881,cy+136),max(0,cx-135):min(2305,cx+136)]
    a,b=np.deg2rad(lat[yy,xx]),np.deg2rad(row['latitude'])
    hav=np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(lon[yy,xx]-row['longitude'])/2)**2
    distance=2*6371.0088*np.arcsin(np.sqrt(np.minimum(hav,1)))
    for radius in all_rings:all_rings[radius].append((yy*2305+xx)[distance<=radius].ravel().astype('int32'))
arrays={}
for radius,rings in all_rings.items():
    width=max(map(len,rings));indices=np.zeros((len(pairs),width),dtype='int32');mask=np.zeros_like(indices,dtype=bool)
    for i,ring in enumerate(rings):indices[i,:len(ring)]=ring;mask[i,:len(ring)]=True
    arrays[f'indices{radius}']=indices;arrays[f'mask{radius}']=mask
np.savez_compressed(HERE/'national-rings.npz',**arrays)
pairs.to_json(HERE/'coordinate-pairs.json',orient='records',indent=2)
manifest=dict(source_lightning_sha256=source_hashes,official_HSR_coordinate_sha256=mapping['source_coordinate_sha256'],
              selected_dates=dates,base_rows=len(d),coordinate_pairs=len(pairs),
              independent_60min10km_raw_labels_match=True,source_selection='Same inherited complete past-lightning + coordinates/time + national-sounding cohort policy as original experiment; no added weather predictors.',
              assets={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in HERE.iterdir() if p.suffix in ('.parquet','.npz','.joblib')})
(HERE/'input-manifest.json').write_text(json.dumps(manifest,indent=2))
print('EXPORT_COMPLETE',len(d),flush=True)
# END: jeraldinekr-max additional20 isolated input export
