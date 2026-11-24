"""One-time export of trusted existing assets, with no writes to their source paths."""
import hashlib,json,pathlib,sys
import numpy as np
import pandas as pd
import joblib
from netCDF4 import Dataset
HERE=pathlib.Path(__file__).parent
SOURCE=pathlib.Path(sys.argv[1])
GEO=pathlib.Path(sys.argv[2])
bundle=joblib.load(HERE/'frozen-model.joblib')
record=json.loads((HERE/'baseline-training-record.json').read_text())
data=pd.read_parquet(SOURCE/'lightning_ranges6_learning.parquet')
prediction=np.load(SOURCE/'lightning_ranges6_predictions.npz')
selected=prediction['test_indices'][:16]
np.savez_compressed(HERE/'model-parity-fixture.npz',
                    x=data.iloc[selected][bundle['features']].to_numpy(dtype='float32'),expected=prediction['test'][:16])
with Dataset('coords',memory=GEO.read_bytes()) as nc:
    lat=np.asarray(nc['lat'][:]);lon=np.asarray(nc['lon'][:])
assert lat.shape==lon.shape==(2881,2305)
a,b=np.deg2rad(lat),np.deg2rad(37.0906)
hav=np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(lon-127.0297)/2)**2
distance=2*6371.0088*np.arcsin(np.sqrt(np.minimum(hav,1)))
rings={str(radius):np.flatnonzero(distance.ravel()<=radius).astype('int32') for radius in (10,30,50)}
np.savez_compressed(HERE/'osan-hsr-rings.npz',**rings)
meta=dict(model_sha256=hashlib.sha256((HERE/'frozen-model.joblib').read_bytes()).hexdigest(),
          inference_sha256=hashlib.sha256((HERE/'frozen_inference.py').read_bytes()).hexdigest(),
          official_HSR_coordinate_sha256=hashlib.sha256(GEO.read_bytes()).hexdigest(),
          source_record_sha256=hashlib.sha256((HERE/'baseline-training-record.json').read_bytes()).hexdigest(),
          center=dict(lat=37.0906,lon=127.0297),HSR_native_orientation='south-to-north verified with existing official HSR_latlon.nc',
          ring_counts={k:len(v) for k,v in rings.items()},features=bundle['features'],thresholds=bundle['thresholds'],
          target_order=bundle['target_order'],train_dates=record['train_dates'],validation_dates=record['validation_dates'],
          prior_test_dates=record['test_dates'])
(HERE/'snapshot.json').write_text(json.dumps(meta,indent=2))
from frozen_inference import predict_bundle
fixture=np.load(HERE/'model-parity-fixture.npz')
actual=predict_bundle(bundle,pd.DataFrame(fixture['x'],columns=bundle['features']))
assert np.allclose(actual,fixture['expected'],rtol=1e-7,atol=1e-7)
print('Frozen existing model parity verified',meta['model_sha256'],meta['ring_counts'])
