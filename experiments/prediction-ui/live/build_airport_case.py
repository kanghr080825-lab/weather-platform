"""Recompute airport targets from actual archived radar pixels and as-of inputs."""
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys
import zipfile
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from airport_registry import AIRPORTS, decorate
from collect_predict import echo_features, lightning_events, KST
from observation_features import build_features, clean_surface
from pipeline import apply_forecasts
from horizon_extension import apply_extension

HERE = Path(__file__).resolve().parent


def build(workspace):
    root = Path(workspace); origin = dt.datetime(2025,7,17,13,tzinfo=KST)
    required = {'202507171250':0,'202507171240':10,'202507171220':30,'202507171150':60}
    frames = {}; hashes = {}
    for path in (root/'algorithm-review/experiments/algorithm-review/results/radar_case14_cache').glob('*.zip'):
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                stamp = Path(name).name[:12]
                if stamp not in required or not name.endswith('.gz'): continue
                compressed = z.read(name); raw = gzip.decompress(compressed)
                assert len(raw) == 1024+2305*2881*2
                assert dt.datetime(*struct.unpack_from('<h5B',raw,3),tzinfo=KST).strftime('%Y%m%d%H%M') == stamp
                assert dt.datetime(*struct.unpack_from('<h5B',raw,10),tzinfo=KST) <= origin
                frames[required[stamp]] = np.frombuffer(raw,dtype='<i2',offset=1024)
                hashes[stamp] = hashlib.sha256(compressed).hexdigest()
    assert set(frames) == {0,10,30,60}
    with zipfile.ZipFile(root/'prediction-data-review-20261123/lightning_2025_verified.zip') as z:
        lgt_raw = gzip.decompress(z.read('2025/20250717.txt.gz'))
    events = lightning_events(lgt_raw,origin-dt.timedelta(hours=6),origin)
    rings = np.load(HERE/'rings.npz'); rows=[]
    for airport in AIRPORTS:
        row={'STN':int(airport['id']),'latitude':airport['latitude'],'longitude':airport['longitude']}
        for lag,values in frames.items():
            for radius in [10,30,50]:
                row.update({f'echo{radius}_{k}_lag{lag}':v for k,v in echo_features(values,rings[f"{airport['id']}_{radius}"]).items()})
        for radius in [10,30,50]:
            for variable in ['max_dbz','fraction_ge35','fraction_ge45','nominal_km2_ge35']:
                for lag in [10,30,60]:
                    key=f'echo{radius}_{variable}';row[f'{key}_change{lag}']=row[key+'_lag0']-row[f'{key}_lag{lag}']
        when=pd.to_datetime([e[0] for e in events]);lon=np.array([e[1] for e in events]);lat=np.array([e[2] for e in events])
        age=(pd.Timestamp(origin)-when).total_seconds().to_numpy()/3600
        a,b=np.deg2rad(lat),np.deg2rad(airport['latitude'])
        distance=2*6371.0088*np.arcsin(np.sqrt(np.minimum(1,np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(lon-airport['longitude'])/2)**2)))
        for radius in [10,30,50]:
            for lag in range(6):row[f'lgt{radius}_lag{lag}']=float(np.log1p(np.sum((distance<=radius)&(age>=lag)&(age<lag+1))))
        rows.append(row)
    surface=pd.read_csv(root/'prediction-data-review-20261123/asos_2025_screened.csv.gz',low_memory=False)
    surface=surface[(surface.TM>=202507170300)&(surface.TM<=202507171300)].copy()
    surface['time']=pd.to_datetime(surface.TM.astype(str),format='%Y%m%d%H%M');surface=clean_surface(surface)
    seed=pd.read_parquet(HERE/'seeds/lightning_ranges6_learning.parquet')
    asof=seed[pd.to_datetime(seed.time).eq(pd.Timestamp(origin).tz_localize(None))].iloc[0]
    sounding={key:float(asof[key]) for key in seed if key.startswith('upper_')}
    features=build_features(pd.DataFrame(rows),surface,sounding,origin)
    features['time']=pd.Timestamp(origin).tz_localize(None)
    result=json.loads((HERE.parent/'history/2025-07-17.json').read_text(encoding='utf-8'))
    result['forecasts']={a['id']:{'STN':int(a['id']),'latitude':a['latitude'],'longitude':a['longitude'],'time':origin.isoformat()} for a in AIRPORTS}
    models=[joblib.load(HERE/n) for n in ['rain-observations.joblib','rain-radar-correction.joblib','model.joblib']]
    with threadpool_limits(limits=2):apply_forecasts(result,features,*models);apply_extension(result,features)
    decorate(result,features);result['default_station']='9009'
    result['history_note']='2025년7월17일13시 공항별 과거 사례 · 실제 공항 좌표의 레이더·번개와 인근ASOS 보조입력 · 학습에 포함된 날의 재현'
    result['source_radar_sha256']=hashes;result['calculated_at']=dt.datetime.now(KST).isoformat()
    (HERE.parent/'history/2025-07-17.json').write_text(json.dumps(result,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    features.to_parquet(HERE.parent/'history/airport-case-features.parquet',index=False)
    print('Recomputed15airports from four actual native radar frames; no city forecast relabeling.')

if __name__=='__main__':build(sys.argv[1])
