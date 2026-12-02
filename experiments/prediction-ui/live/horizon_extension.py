"""Additional, independently trained forecast heads; existing heads stay frozen."""
from functools import lru_cache
from pathlib import Path
import joblib
import numpy as np
from scipy.special import logit


@lru_cache(maxsize=1)
def bundle():
    path = Path(__file__).with_name('horizon-extension.joblib')
    return joblib.load(path) if path.exists() else None


def apply_extension(result, frame):
    model = bundle()
    if model is None:
        return result
    x = frame[model['features']].to_numpy(dtype='float32')
    scores = {}
    for target, head in model['heads'].items():
        p = head['model'].predict_proba(x)[:, 1]
        p = head['calibrator'].predict_proba(logit(np.clip(p, 1e-5, 1-1e-5)).reshape(-1, 1))[:, 1]
        scores[target] = p
    rain_probability = rain_amount = None
    if 'rain30' in model:
        rain = model['rain30']
        rx = frame[rain['features']].to_numpy(dtype='float32')
        rp = rain['classifier'].predict_proba(rx)[:, 1]
        rain_probability = rain['calibrator'].predict_proba(logit(np.clip(rp, 1e-5, 1-1e-5)).reshape(-1, 1))[:, 1]
        rain_amount = np.maximum(0., rain['regressor'].predict(rx))
    bands = ['0_30km', '30_50km', 'within50km']
    for i, station in enumerate(frame.STN):
        f = result['forecasts'][str(int(station))]
        for minutes in [120, 180]:
            p = [float(scores[f'{minutes}m_{b}'][i]) for b in bands]
            prior = 60 if minutes == 120 else 120
            p = [max(v, f[f'probability_{prior}m_{b}']) for v, b in zip(p, bands)]
            p[2] = max(p[2], p[0], p[1])
            # Union cannot exceed the sum of the two disjoint spatial bands.
            if p[2] > p[0]+p[1]:
                deficit = (p[2]-p[0]-p[1])/2
                p[0] += deficit; p[1] += deficit
            prior_intersection = max(0., f[f'probability_{prior}m_0_30km']+f[f'probability_{prior}m_30_50km']-f[f'probability_{prior}m_within50km'])
            deficit = max(0., p[2]+prior_intersection-p[0]-p[1])
            add_a = min(deficit/2, p[2]-p[0])
            add_b = min(deficit-add_a, p[2]-p[1])
            p[0] += deficit-add_b; p[1] += add_b
            for b, v in zip(bands, p):
                f[f'probability_{minutes}m_{b}'] = min(1., v)
            threshold = model['heads'][f'{minutes}m_within50km']['threshold']
            f[f'occurrence_{minutes}m_within50km'] = bool(p[2] >= threshold)
        if 'rain30' in model:
            rp = float(rain_probability[i]); ra = float(rain_amount[i])
            f['rain_probability_30m'] = min(rp, f['rain_probability_60m'])
            f['rain_amount_mm_30m'] = min(ra, f['rain_amount_mm_60m'])
            f['rain_occurrence_30m'] = bool(f['rain_probability_30m'] >= rain['threshold'])
        f['horizon_extension_version'] = model['version']
    result['supported_horizons'] = {'rain': ([30, 60, 120, 240] if 'rain30' in model else [60, 120, 240]), 'lightning': [30, 60, 120, 180]}
    if 'rain30' in model:
        result['rain_target'] = 'Measured AWS30min rain plus existing1/2/4h Plan1; experimental'
    result['extension_version'] = model['version']
    return result
