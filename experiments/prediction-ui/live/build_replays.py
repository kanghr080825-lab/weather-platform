"""Recompute historical predictions from archived as-of features, without API calls."""
import datetime as dt
import hashlib
import json
import pathlib
import sys
import joblib
import pandas as pd
from pipeline import apply_forecasts
from horizon_extension import apply_extension
from map_observations import coordinates, layer
from threadpoolctl import threadpool_limits

HERE = pathlib.Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))


def build(root):
    raise RuntimeError("Legacy city replay generation retired: targets are fixed to15airports")
    destination = HERE.parent/'history'; destination.mkdir(exist_ok=True)
    base, rain, lightning = [joblib.load(HERE/name) for name in ['rain-observations.joblib', 'rain-radar-correction.joblib', 'model.joblib']]
    for day in ['2026-11-23', '2026-11-24']:
        source = pathlib.Path(root)/day
        features = pd.read_parquet(source/'features.parquet')
        surface = pd.read_parquet(source/'surface-window.parquet')
        events = pd.read_parquet(source/'lightning-window.parquet')
        origin = dt.datetime.fromisoformat(day+'T12:00:00+09:00')
        assert (pd.to_datetime(features.time) == pd.Timestamp(origin).tz_localize(None)).all()
        assert set(features.STN.astype(int)) == {108, 119, 133, 159}
        result = {'status': 'success', 'historical': True, 'model_plan': 'plan1', 'experimental': True,
            'operational_probability_approved': False, 'history_note': '당시 관측자료로 재계산한 과거 예측 · 실제 당시 발행 예보가 아닙니다.',
            'prediction_time': origin.isoformat(), 'radar_time': (origin-dt.timedelta(minutes=10)).isoformat(),
            'calculated_at': dt.datetime.now(KST).isoformat(), 'forecasts': {},
            'training': {'message': '과거 관측 재계산 · 추가 시간 구간은 별도 학습 모델'},
            'source_features_sha256': hashlib.sha256((source/'features.parquet').read_bytes()).hexdigest()}
        for row in features.itertuples():
            result['forecasts'][str(int(row.STN))] = {'STN': int(row.STN), 'time': origin.isoformat(),
                'latitude': float(row.latitude), 'longitude': float(row.longitude)}
        with threadpool_limits(limits=2):
            apply_forecasts(result, features, base, rain, lightning)
            apply_extension(result, features)
        coord = coordinates((source/'raw/station-coordinates.txt').read_bytes())
        result['map_observations'] = layer(list(events.itertuples(index=False, name=None)), surface, coord, origin)
        (destination/(day+'.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(day, 'replayed', 'rain icons', len(result['map_observations']['rain']), 'lightning icons', result['map_observations']['lightning_total_in_view'])

if __name__ == '__main__': build(sys.argv[1])
