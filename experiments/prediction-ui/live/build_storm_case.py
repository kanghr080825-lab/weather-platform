"""Replay a measured summer storm with complete per-horizon lightning overlays."""
import datetime as dt
import gzip
import hashlib
import json
import pathlib
import sys
import zipfile
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from collect_predict import lightning_events, KST
from pipeline import apply_forecasts
from horizon_extension import apply_extension
from map_observations import layer, coordinates
from train_rain30 import parse, rain_label

HERE = pathlib.Path(__file__).resolve().parent


def build(workspace):
    raise RuntimeError("City target generation retired: use build_airport_case.py for the locked15airports")
    root = pathlib.Path(workspace)
    origin = dt.datetime(2025, 7, 17, 13, tzinfo=KST)
    names = {'254': '순창군', '247': '남원', '289': '산청', '285': '합천', '159': '부산'}
    seed = pd.read_parquet(HERE/'seeds/lightning_ranges6_learning.parquet')
    features = seed[pd.to_datetime(seed.time).eq(pd.Timestamp(origin).tz_localize(None)) & seed.STN.isin(map(int, names))].copy()
    assert len(features) == len(names)
    models = [joblib.load(HERE/n) for n in ['rain-observations.joblib', 'rain-radar-correction.joblib', 'model.joblib']]
    fields = set(models[0]['features']) | set(models[1]['radar_features']) | set(models[2]['features'])
    features = features[['STN', 'time', 'latitude', 'longitude']+sorted(fields-{'STN', 'time', 'latitude', 'longitude'})]
    with zipfile.ZipFile(root/'prediction-data-review-20261123/lightning_2025_verified.zip') as z:
        raw = gzip.decompress(z.read('2025/20250717.txt.gz'))
    events = lightning_events(raw, origin-dt.timedelta(hours=13), origin+dt.timedelta(hours=11))
    cols = ['TM', 'STN', 'RN', 'IR']
    surface = pd.read_csv(root/'prediction-data-review-20261123/asos_2025_screened.csv.gz', usecols=cols)
    surface = surface[(surface.TM >= 202507171300)&(surface.TM <= 202507171700)].copy()
    surface['time'] = pd.to_datetime(surface.TM.astype(str), format='%Y%m%d%H%M')
    surface.loc[(surface.IR == 3)&(surface.RN < 0), 'RN'] = 0
    surface.loc[(surface.RN < 0)|(surface.IR == 4), 'RN'] = np.nan
    positions = coordinates((root/'horizon-output/replay-evidence/2026-11-23/raw/station-coordinates.txt').read_bytes())
    # Matched historical seed coordinates take precedence over later metadata.
    for row in seed.drop_duplicates('STN').itertuples():
        positions[int(row.STN)] = {'longitude': float(row.longitude), 'latitude': float(row.latitude)}
    minute_rain = []
    for path in sorted((root/'horizon-output/aws-minute').glob('*-2025-07-17.txt')):
        stn = int(path.name.split('-')[0]); amount = rain_label(parse(path.read_bytes()), pd.Timestamp(origin).tz_localize(None))
        if np.isfinite(amount) and amount >= .1 and stn in positions:
            minute_rain.append({'station': stn, **positions[stn], 'amount_mm': round(amount, 3), 'time': (origin+dt.timedelta(minutes=30)).isoformat()})
    result = {'status': 'success', 'model_plan': 'plan1', 'historical': True, 'training_case': True,
        'operational_probability_approved': False, 'prediction_time': origin.isoformat(),
        'radar_time': (origin-dt.timedelta(minutes=10)).isoformat(), 'calculated_at': dt.datetime.now(KST).isoformat(),
        'default_station': '254', 'station_names': names, 'forecasts': {},
        'history_note': '2025년 7월17일13시 순창군 중심 사례 · 학습에 포함된 사례 재현이며 독립 성능 검증이 아닙니다.',
        'source_lightning_sha256': hashlib.sha256(raw).hexdigest(),
        'training': {'message': '호우·번개 과거 사례 재현 · 학습 포함 사례'}}
    for row in features.itertuples():
        result['forecasts'][str(int(row.STN))] = {'STN': int(row.STN), 'latitude': float(row.latitude), 'longitude': float(row.longitude), 'time': origin.isoformat()}
    with threadpool_limits(limits=2):
        apply_forecasts(result, features, *models); apply_extension(result, features)
    result['map_observations_by_horizon'] = {str(m): layer(events, surface, positions, origin, minutes=m, future=True,
        minute_rain=minute_rain if m == 30 else None) for m in [30, 60, 120, 240]}
    result['map_observations'] = result['map_observations_by_horizon']['60']
    (HERE.parent/'history/2025-07-17.json').write_text(json.dumps(result, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(json.dumps({'origin': origin.isoformat(), 'windows': {m: {'lightning': v['lightning_total_in_view'], 'rain_stations': len(v['rain'])} for m,v in result['map_observations_by_horizon'].items()}}, indent=2))

if __name__ == '__main__': build(sys.argv[1])
