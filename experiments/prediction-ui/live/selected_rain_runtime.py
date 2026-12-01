"""Selected rain routing. Activation requires a verified, complete artifact package.

No provider calls, training, interpolation, or silent fallback happen here.
The selected U-Net is the station-head radar/tabular fusion from the benchmark.
"""
import copy
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
from scipy.special import expit

HERE = Path(__file__).resolve().parent
CONFIG = HERE / 'selected-rain.json'
HISTORY = (60, 50, 40, 30, 20, 10)
SELECTED = {30: {'amount': 'HistGB', 'event': 'current_rain_persistence'},
            **{h: {'amount': 'U-Net+observations', 'event': 'U-Net+observations'}
               for h in (60, 120, 180)}}


def configuration():
    config = json.loads(CONFIG.read_text(encoding='utf-8'))
    if config['selection'] != {str(k): v for k, v in SELECTED.items()}:
        raise ValueError('Selected rain routing differs from the approved selection')
    return config


def verified_file(root, spec):
    root = Path(root).resolve()
    path = (root / spec['path']).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError('Selected model artifact missing or outside package')
    if hashlib.sha256(path.read_bytes()).hexdigest() != spec['sha256']:
        raise ValueError('Selected model artifact checksum mismatch')
    return path


def normalize_tabular(frame, names, scaler):
    if set(names) - set(frame):
        raise ValueError('Selected U-Net input feature schema missing')
    raw = frame[names].to_numpy(dtype='float32')
    median, mean, sd = (np.asarray(scaler[k]) for k in ('median', 'mean', 'sd'))
    if any(v.shape != (len(names),) or not np.isfinite(v).all()
           for v in (median, mean, sd)) or (sd <= 0).any():
        raise ValueError('Invalid frozen tabular normalization')
    clean = np.where(np.isfinite(raw), raw, median)
    return np.concatenate([np.clip((clean-mean)/sd, -10, 10),
                           (~np.isfinite(raw)).astype(float)], axis=1).astype('float32')


def radar_patch(native, center):
    """Exact benchmark quantization: south-to-north native grid, 4x4 pooling."""
    y, x = map(int, center)
    a = np.asarray(native).reshape(2881, 2305)
    if y < 128 or x < 128 or y+128 > 2881 or x+128 > 2305:
        raise ValueError('Selected radar patch outside native grid')
    patch = a[y-128:y+128, x-128:x+128]
    valid = patch >= -20000
    dbz = np.where(patch > -20000, np.clip(patch/100, -10, 70), -10)
    pooled = np.where(valid, dbz, -10).reshape(64, 4, 64, 4).max(axis=(1, 3))
    fraction = valid.reshape(64, 4, 64, 4).mean(axis=(1, 3))
    return np.stack([np.round((pooled+10)*255/80),
                     np.round(fraction*255)]).astype('uint8')


def prepare_inputs(frame, native_frames, centers, metadata, scaler, origin):
    import pandas as pd
    origin = pd.Timestamp(origin)
    if set(frame.STN.astype(str)) != set(centers):
        raise ValueError('Selected radar centers do not match fixed forecast targets')
    if frame.STN.duplicated().any() or not (pd.to_datetime(frame.time) == origin.tz_localize(None)).all():
        raise ValueError('Selected input stations/origin mismatch')
    sequence = []
    for lag in HISTORY:
        stamp = (origin-pd.Timedelta(minutes=lag)).strftime('%Y%m%d%H%M')
        if stamp not in native_frames:
            raise ValueError('Exact selected six-frame radar history missing')
        values, created = native_frames[stamp]
        if pd.Timestamp(created) > origin:
            raise ValueError('Radar creation is later than forecast origin')
        sequence.append(np.stack([radar_patch(values, centers[str(int(s))]) for s in frame.STN]))
    radar = np.stack(sequence, axis=1).astype('float32') / 255
    tab = normalize_tabular(frame, metadata['tab_features'], scaler)
    return radar, tab


def apply_predictions(result, frame, amount30, predictions, thresholds, version):
    """Replace only selected rain heads; preserve lightning and legacy 4h fields."""
    if set(predictions) != {60, 120, 180} or set(thresholds) != {60, 120, 180}:
        raise ValueError('Independent 1/2/3h rain heads required')
    if set(frame.STN.astype(str)) != set(result['forecasts']):
        raise ValueError('Selected model target order/set mismatch')
    n = len(frame)
    amount30 = np.asarray(amount30)
    observed = frame.RN.to_numpy(dtype=float)
    if amount30.shape != (n,) or not np.isfinite(amount30).all() or (amount30 < 0).any():
        raise ValueError('Invalid selected HistGB amount')
    if not np.isfinite(observed).all() or (observed < 0).any():
        raise ValueError('Current rain observation unavailable; not dry')
    if 'surface_aux_available' in frame and not frame.surface_aux_available.eq(1).all():
        raise ValueError('Auxiliary observation missing')
    for h, (p, a) in predictions.items():
        if not 0 <= thresholds[h] <= 1:
            raise ValueError('Invalid frozen rain threshold')
        if any(np.asarray(v).shape != (n,) or not np.isfinite(v).all() for v in (p, a)):
            raise ValueError('Invalid selected prediction shape/values')
        if (np.asarray(p) < 0).any() or (np.asarray(p) > 1).any() or (np.asarray(a) < 0).any():
            raise ValueError('Selected rain probability/amount outside bounds')
    updated = copy.deepcopy(result)
    for i, station in enumerate(frame.STN):
        f = updated['forecasts'][str(int(station))]
        # Benchmark persistence: current hourly rain * 0.5 >= 0.1mm.
        f['rain_probability_30m'] = float(observed[i]*0.5 >= 0.1)
        f['rain_occurrence_30m'] = bool(f['rain_probability_30m'])
        f['rain_threshold_30m'] = 0.5
        # Standalone HistGB: do not cap it by the 1h forecast.
        f['rain_amount_mm_30m'] = float(amount30[i])
        for h, (p, a) in predictions.items():
            f[f'rain_probability_{h}m'] = float(p[i])
            f[f'rain_occurrence_{h}m'] = bool(p[i] >= thresholds[h])
            f[f'rain_threshold_{h}m'] = float(thresholds[h])
            f[f'rain_amount_mm_{h}m'] = float(a[i])
        f['rain_model_selection'] = SELECTED
        f['rain_model_version'] = version
        f['rain_probability_30m_kind'] = 'binary_persistence_not_calibrated_probability'
    updated.setdefault('supported_horizons', {})['rain'] = [30, 60, 120, 180, 240]
    updated['rain_model_selection_version'] = version
    updated['rain_target'] = 'Selected 30m HistGB/persistence and independent 1/2/3h U-Net+observations; 4h legacy'
    updated['rain_4h_model'] = 'legacy_plan1_unchanged_not_selected'
    return updated


def load_package(config):
    """Validate every asset before enabling selected inference."""
    root = HERE / config['package_directory']
    manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    if manifest['target_registry_version'] != 'airports-21-v1':
        raise ValueError('Selected package airport registry mismatch')
    if manifest['variant'] != 'raw' or manifest['architecture'] != 'U-Net':
        raise ValueError('Selected U-Net observation-fusion variant required')
    paths = {k: verified_file(root, v) for k, v in manifest['files'].items()}
    required = {'unet_1_2h', 'unet_3h', 'tab_scaler', 'metadata', 'radar_centers', 'rain30'}
    if not required.issubset(paths):
        raise ValueError('Selected package incomplete')
    return manifest, paths


def apply_selected(result, frame, out):
    config = configuration()
    if not config['enabled']:
        return result
    manifest, paths = load_package(config)
    from selected_rain_unet import predict_checkpoint
    data = np.load(Path(out)/'selected-rain-inputs.npz', allow_pickle=False)
    if not np.array_equal(data['stations'], frame.STN.to_numpy()):
        raise ValueError('Selected input archive station ordering mismatch')
    if str(data['origin'].item()) != result['prediction_time']:
        raise ValueError('Selected input archive forecast origin mismatch')
    predictions, thresholds = {}, {}
    for h in (60, 120, 180):
        key = 'unet_3h' if h == 180 else 'unet_1_2h'
        spec = manifest['rain_heads'][str(h)]
        p, amount = predict_checkpoint(paths[key], data['radar'], data['tab'], h, spec)
        predictions[h] = (p, amount)
        thresholds[h] = spec['threshold']
    rain30 = joblib.load(paths['rain30'])['rain30']
    amount30 = np.maximum(rain30['regressor'].predict(frame[rain30['features']].to_numpy(dtype='float32')), 0)
    return apply_predictions(result, frame, amount30, predictions, thresholds, manifest['version'])


def save_live_inputs(frame, native_frames, origin, out):
    config = configuration()
    if not config['enabled']:
        return
    _, paths = load_package(config)
    centers = json.loads(paths['radar_centers'].read_text(encoding='utf-8'))
    metadata = json.loads(paths['metadata'].read_text(encoding='utf-8'))
    with np.load(paths['tab_scaler'], allow_pickle=False) as scaler:
        radar, tab = prepare_inputs(frame, native_frames, centers, metadata, scaler, origin)
    np.savez_compressed(Path(out)/'selected-rain-inputs.npz', radar=radar, tab=tab,
                        stations=frame.STN.to_numpy(), origin=origin.isoformat())
