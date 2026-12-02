# BEGIN: jeraldinekr-max latest radar and lightning test prediction
"""Runs only in Actions: provider key stays in GitHub Secrets, raw stays in artifacts."""
import datetime as dt
import gzip
import hashlib
import json
import os
import pathlib
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from inference import predict_bundle, predict_rain_bundle
from plan1_runtime import rain_predict
from observation_features import surface_table, clean_surface, sounding_features, build_features
from map_observations import coordinates as map_coordinates, layer as observation_layer
from map_observations import layers as observation_layers
from airport_registry import sites as airport_sites, decorate as airport_result

HERE = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path('live-output')
KST = dt.timezone(dt.timedelta(hours=9))
KEY = os.environ.get('KMA_API_KEY', '').strip()
LEDGER = []


class ProviderError(Exception):
    pass


def fetch_once(kind, endpoint, params, limit):
    if not KEY:
        raise ProviderError('GitHub Secret KMA_API_KEY is missing')
    url = endpoint + '?' + urllib.parse.urlencode({**params, 'authKey': KEY})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'weather-platform-live-test/1.0'}), timeout=45) as response:
            raw = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        # Never include exception strings: urllib exceptions may contain the key-bearing URL.
        if kind == 'radar' and exc.code == 429:
            retry_after = exc.headers.get('Retry-After', '') if exc.headers else ''
            delay = max(30, int(retry_after)) if retry_after.isascii() and retry_after.isdigit() and len(retry_after) <= 6 else 60 if retry_after else 30
            error = ProviderError('radar: HTTP 429; check permission/quota')
            error.retry_after_seconds = delay
            raise error from None
        raise ProviderError(f'{kind}: HTTP {exc.code}; check permission/quota') from None
    except (urllib.error.URLError, TimeoutError):
        raise ProviderError(f'{kind}: network timeout or connection failure') from None
    if len(raw) > limit:
        raise ProviderError(f'{kind}: response exceeded configured size cap')
    if KEY.encode() in raw:
        raise ProviderError(f'{kind}: provider echoed credential; response will not be stored')
    LEDGER.append({'kind': kind, 'params': params, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(), 'seconds': round(time.monotonic()-started, 3), 'received_kst': dt.datetime.now(KST).isoformat()})
    time.sleep(10 if kind == 'radar' else 1.5)
    return raw


def fetch(kind, endpoint, params, limit):
    attempts = 3 if kind == 'radar' else 2
    for attempt in range(attempts):
        try:
            return fetch_once(kind, endpoint, params, limit)
        except ProviderError as exc:
            throttled = kind == 'radar' and 'HTTP 429' in str(exc)
            retryable = throttled or 'network timeout' in str(exc) or any(f'HTTP {code}' in str(exc) for code in [500, 502, 503, 504])
            if not retryable or attempt == attempts - 1:
                raise
            delay = getattr(exc, 'retry_after_seconds', 30) if throttled else (10 if kind == 'radar' else 3)
            print(f'{kind}: retry {attempt + 2}/{attempts} after {delay}s', flush=True)
            time.sleep(delay)


def radar_frame(observed, cutoff, cache):
    stamp = observed.strftime('%Y%m%d%H%M')
    if stamp in cache:
        return cache[stamp]
    payload = fetch('radar', 'https://apihub.kma.go.kr/api/typ04/url/rdr_cmp_file.php', {'tm': stamp, 'data': 'bin', 'cmp': 'hsr'}, 4*1024**2)
    if not payload.startswith(b'\x1f\x8b'):
        return None
    raw = gzip.decompress(payload)
    if len(raw) != 1024 + 2305*2881*2 or raw[0] != 1 or struct.unpack_from('<h', raw, 1)[0] != 5 or struct.unpack_from('<4h', raw, 20) != (2305, 2881, 1, 500) or raw[18] != 1 or raw[33] != 1:
        raise ProviderError('radar: unsupported native grid/product header')
    actual = dt.datetime(*struct.unpack_from('<h5B', raw, 3), tzinfo=KST)
    created = dt.datetime(*struct.unpack_from('<h5B', raw, 10), tzinfo=KST)
    if actual != observed:
        raise ProviderError('radar: observation timestamp mismatch')
    path = OUT/'raw'/f'{stamp}.hsr.native.bin.gz'
    path.write_bytes(payload)
    cache[stamp] = (np.frombuffer(raw, dtype='<i2', offset=1024), created)
    if created > cutoff:
        return None
    return cache[stamp]


def echo_features(values, indices):
    v = values[indices]
    numeric = v > -20000
    count = int(numeric.sum())
    result = {'max_dbz': float(v[numeric].max()/100) if count else np.nan,
              'numeric_fraction': count/len(v), 'null_fraction': float(np.mean(v == -25000)),
              'outside_fraction': float(np.mean(v == -30000)), 'floor_fraction': float(np.mean(v == -20000)),
              'other_below_floor_fraction': float(np.mean((v < -20000) & (v != -25000) & (v != -30000)))}
    for threshold in [35, 45]:
        strong = int((v >= threshold*100).sum())
        result[f'fraction_ge{threshold}'] = strong/count if count else np.nan
        result[f'nominal_km2_ge{threshold}'] = strong*.25 if count else np.nan
    return result


def lightning_events(raw, start, end):
    text = raw.decode('euc-kr', errors='strict')
    if '#START7777' not in text or '#7777END' not in text:
        raise ProviderError('lightning: incomplete/unsupported response; missing data is not zero events')
    events = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        parts = line.split()
        if len(parts) < 8 or not parts[0].isdigit():
            raise ProviderError('lightning: unrecognized event schema')
        try:
            when = dt.datetime.fromisoformat(parts[1]+'T'+parts[2])
            if when.tzinfo is None:
                raise ValueError('timezone missing')
            lon, lat = float(parts[5]), float(parts[6])
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError('invalid coordinates')
        except (ValueError, IndexError):
            raise ProviderError('lightning: invalid timestamp/coordinates') from None
        if start < when <= end:
            record = (when, lon, lat)
            if parts[0] in events and events[parts[0]] != record:
                raise ProviderError('lightning: inconsistent duplicate event id')
            events[parts[0]] = record
    return list(events.values())


def load_lightning_window(begin, end):
    raw = fetch('lightning', 'https://apihub.kma.go.kr/api/typ01/url/lgt_kma_nx1.php', {'tm1': begin.strftime('%Y%m%d%H%M'), 'tm2': end.strftime('%Y%m%d%H%M'), 'help': '0'}, 8*1024**2)
    (OUT/'raw'/f'lightning-{begin:%Y%m%d%H%M}.txt').write_bytes(raw)
    return lightning_events(raw, begin, end)


def load_surface_window(anchor):
    sfc_raw = fetch('ASOS', 'https://apihub.kma.go.kr/api/typ01/url/kma_sfctm3.php',
        {'tm1': min(anchor-dt.timedelta(hours=10), anchor.replace(hour=0, minute=0, second=0, microsecond=0)).strftime('%Y%m%d%H%M'), 'tm2': anchor.strftime('%Y%m%d%H%M'), 'stn': '0', 'help': '1'}, 16*1024**2)
    (OUT/'raw'/'asos-last10h.txt').write_bytes(sfc_raw)
    surface = clean_surface(surface_table(sfc_raw))
    return surface


def run(request, now=None):
    from selected_rain_runtime import configuration, load_package, save_live_inputs
    selection = configuration()
    if selection['enabled']:
        load_package(selection)  # Fail before provider requests if artifacts are incomplete.
    clicked = dt.datetime.fromisoformat(request['requested_at']).astimezone(KST)
    now = now or dt.datetime.now(KST)
    historical = request.get('historical') is True
    if historical and clicked.strftime('%Y-%m-%d') not in {'2026-11-23', '2026-11-24'}:
        raise ProviderError('Unsupported historical date')
    if not historical and abs((now-clicked).total_seconds()) > 15*60:
        raise ProviderError('Request expired; click latest again')
    aligned = clicked.replace(minute=0, second=0, microsecond=0)
    cache = {}
    frames = None
    # Native ten-minute alignment, no silent substitution of a different lag.
    for fallback in [0]:
        anchor = aligned-dt.timedelta(minutes=fallback)
        candidate = {}
        for minutes, lag in [(10, 0), (20, 10), (40, 30), (70, 60)]:
            frame = radar_frame(anchor-dt.timedelta(minutes=minutes), anchor, cache)
            if frame is None or frame[1] > anchor:
                break
            candidate[lag] = frame[0]
        if len(candidate) == 4:
            frames = candidate
            break
    if frames is None:
        raise ProviderError('Latest radar set is not yet available; existing historical result was preserved')
    if selection['enabled']:
        # Keep legacy feature lags frozen; separately collect the exact neural sequence.
        for minutes in [60, 50, 40, 30, 20, 10]:
            if radar_frame(anchor-dt.timedelta(minutes=minutes), anchor, cache) is None:
                raise ProviderError('Selected U-Net exact radar history unavailable')
    start = anchor-dt.timedelta(hours=6)
    events = []
    # Smaller requests avoid a slow six-hour query; windows are disjoint (left-open, right-closed).
    for hour in range(6):
        begin = start+dt.timedelta(hours=hour)
        end = begin+dt.timedelta(hours=1)
        events.extend(load_lightning_window(begin, end))
    sites = airport_sites()
    rings = np.load(HERE/'rings.npz')
    rows = []
    for station, coord in sites.items():
        row = {'STN': int(station), **coord}
        for lag, values in frames.items():
            for radius in [10, 30, 50]:
                row.update({f'echo{radius}_{k}_lag{lag}': v for k, v in echo_features(values, rings[f'{station}_{radius}']).items()})
        for radius in [10, 30, 50]:
            for variable in ['max_dbz', 'fraction_ge35', 'fraction_ge45', 'nominal_km2_ge35']:
                for lag in [10, 30, 60]:
                    key = f'echo{radius}_{variable}'
                    row[f'{key}_change{lag}'] = row[key+'_lag0']-row[f'{key}_lag{lag}']
        counts = {(r, lag): 0 for r in [10, 30, 50] for lag in range(6)}
        for when, lon, lat in events:
            age = (anchor-when).total_seconds()/3600
            lag = int(age)  # (t-lag-1h,t-lag] as in hourly training.
            if not 0 <= lag < 6:
                continue
            a, b = np.deg2rad([lat, coord['latitude']])
            distance = 2*6371.0088*np.arcsin(np.sqrt(min(1, np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(lon-coord['longitude'])/2)**2)))
            for radius in [10, 30, 50]:
                if distance <= radius:
                    counts[radius, lag] += 1
        row.update({f'lgt{r}_lag{lag}': float(np.log1p(n)) for (r, lag), n in counts.items()})
        rows.append(row)
    bundle = joblib.load(HERE/'model.joblib')
    frame = pd.DataFrame(rows)
    if set(bundle['features'])-set(frame.columns):
        raise ProviderError('Model feature schema mismatch')
    surface = load_surface_window(anchor)
    utc_cutoff = (anchor-dt.timedelta(hours=3)).astimezone(dt.timezone.utc)
    upper_utc = utc_cutoff.replace(hour=utc_cutoff.hour//12*12, minute=0, second=0, microsecond=0)
    upper_raw = fetch('radiosonde', 'https://apihub.kma.go.kr/api/typ01/url/upp_temp.php',
        {'tm': upper_utc.strftime('%Y%m%d%H%M'), 'stn': '0', 'pa': '0', 'help': '1'}, 16*1024**2)
    (OUT/'raw'/'radiosonde-latest.txt').write_bytes(upper_raw)
    upper = sounding_features(upper_raw, upper_utc.astimezone(KST), anchor)
    frame = build_features(frame, surface, upper, anchor)
    frame['time'] = pd.Timestamp(anchor).tz_localize(None)
    if selection['enabled']:
        # The tabular fusion was trained with the actual past-ten-minute count.
        counts10 = []
        for row in rows:
            count = 0
            for when, lon, lat in events:
                if not anchor-dt.timedelta(minutes=10) < when <= anchor:
                    continue
                a, b = np.deg2rad([lat, row['latitude']])
                hav = np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(lon-row['longitude'])/2)**2
                count += 2*6371.0088*np.arcsin(np.sqrt(min(1, hav))) <= 50
            counts10.append(count)
        frame['past10_lgt50'] = counts10
        save_live_inputs(frame, cache, anchor, OUT)
    frame.to_parquet(OUT/'features.parquet', index=False)
    surface.to_parquet(OUT/'surface-window.parquet', index=False)
    pd.DataFrame(events, columns=['time', 'longitude', 'latitude']).to_parquet(OUT/'lightning-window.parquet', index=False)
    rain_base_bundle = joblib.load(HERE/'rain-observations.joblib')
    rain_correction = joblib.load(HERE/'rain-radar-correction.joblib')
    if set(rain_base_bundle['features'])-set(frame.columns):
        raise ProviderError('Plan1 observation feature schema mismatch')
    with threadpool_limits(limits=2):
        rain_probabilities, rain_amounts = rain_predict(rain_base_bundle, rain_correction, frame)
        probabilities = predict_bundle(bundle, frame)
    metadata, rain_map_status = {}, 'available'
    try:
        station_raw = fetch('station_coordinates', 'https://apihub.kma.go.kr/api/typ01/url/stn_inf.php',
            {'inf': 'SFC', 'stn': '0', 'tm': anchor.strftime('%Y%m%d%H%M'), 'help': '1'}, 4*1024**2)
        (OUT/'raw'/'station-coordinates.txt').write_bytes(station_raw)
        metadata = map_coordinates(station_raw)
    except (ProviderError, ValueError):
        rain_map_status = 'coordinates_unavailable'
    map_data = observation_layer(events, surface, metadata, anchor, rain_map_status)
    rain_thresholds = {r['horizon_hours']: r['threshold'] for r in rain_correction['scope']['rows'] if r['model'] == 'TenYearPlusRadarCorrection'}
    forecasts = {}
    for row, probabilities_row, rain_probability, rain_amount in zip(rows, probabilities, rain_probabilities, rain_amounts):
        forecast = {'STN': row['STN'], 'time': anchor.isoformat(), 'longitude': row['longitude'], 'latitude': row['latitude']}
        for j, hours in enumerate([1, 2, 4]):
            forecast[f'rain_probability_{hours*60}m'] = float(rain_probability[j])
            forecast[f'rain_occurrence_{hours*60}m'] = bool(rain_probability[j] >= rain_thresholds[hours])
            forecast[f'rain_amount_mm_{hours*60}m'] = float(rain_amount[j])
        for target, probability in zip(bundle['target_order'], probabilities_row):
            forecast['probability_'+target] = float(probability)
        # Thresholds were selected on the historical validation split, not approved warning criteria.
        for minutes in [30, 60]:
            key = f'{minutes}m_within50km'
            index = bundle['target_order'].index(key)
            forecast['occurrence_'+key] = bool(probabilities_row[index] >= bundle['thresholds'][index])
        forecasts[str(row['STN'])] = forecast
    result = {'status': 'success', 'request_id': request['id'], 'requested_at': clicked.isoformat(),
            'prediction_time': anchor.isoformat(), 'calculated_at': dt.datetime.now(KST).isoformat(),
            'radar_time': (anchor-dt.timedelta(minutes=10)).isoformat(), 'forecasts': forecasts,
            'experimental': True, 'operational_probability_approved': False,
            'rain_target': 'Plan1: ten-summer observation base plus radar correction; cumulative1/2/4h rain>=0.1mm and expected totalmm; no30min rain model',
            'model_plan': 'plan1', 'compute': 'cpu',
            'map_observations': map_data,
            'map_observations_by_horizon': observation_layers(events, surface, metadata, anchor, rain_map_status),
            'threshold_policy': 'Historical validation-F1 thresholds for overall50km only; experimental, not official alerts',
            'limitations': ['Model trained on selected summer2025 cases, not validated for all seasons or arbitrary ten-minute origins.', 'Fixed 21 target coordinates (15 official airports, 6 air bases approximate and unverified); ground features use explicitly labelled nearby ASOS auxiliary observations.', 'Actual latest input availability can lag the button click.']}
    from horizon_extension import apply_extension
    result = apply_extension(result, frame)
    from selected_rain_runtime import apply_selected
    result = apply_selected(result, frame, OUT)
    if historical:
        result['historical'] = True
        result['history_note'] = '당시 관측자료로 재계산한 과거 예측 · 실제 당시 발행 예보가 아닙니다.'
    return airport_result(result, frame)


def main():
    OUT.mkdir(exist_ok=True)
    (OUT/'raw').mkdir(exist_ok=True)
    request_path = pathlib.Path(os.environ.get('WEATHER_REQUEST_FILE', str(HERE/'request.json')))
    request = json.loads(request_path.read_text())
    try:
        result = run(request)
    except Exception as exc:
        # ProviderError strings are authored above; unexpected exception messages are never emitted.
        result = {'status': 'error', 'request_id': request.get('id'), 'message': str(exc) if isinstance(exc, ProviderError) else f'Processing failed: {type(exc).__name__}'}
    (OUT/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT/'manifest.json').write_text(json.dumps(LEDGER, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k in ['status', 'request_id', 'message', 'prediction_time']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
# END: jeraldinekr-max latest radar and lightning test prediction
