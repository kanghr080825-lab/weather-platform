"""User-locked set of 21 targets (15 civil airports and 6 air bases); ASOS inputs are auxiliary, not airport observations."""
import json
import math
from datetime import datetime, timezone, timedelta
from pathlib import Path

VERSION = 'airports-21-v1'
ICAOS = {'RKSI', 'RKSS', 'RKPK', 'RKPC', 'RKTN', 'RKTU', 'RKJB', 'RKNY', 'RKJJ', 'RKPU', 'RKJY', 'RKPS', 'RKTH', 'RKJK', 'RKNW', 'RKSM', 'RKSW', 'RKTP', 'RKTI', 'RKNN', 'RKTY'}
CATALOG_PATH = Path(__file__).with_name('airports.json')
import hashlib
REGISTRY = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
assert hashlib.sha256(json.dumps(REGISTRY, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == 'ccbf491216153794360e8ea600acf66af3ef712fd4cb19664a89bb5fed393640', 'The user-locked airport catalog changed'
AIRPORTS = REGISTRY['airports']
assert REGISTRY['locked'] and REGISTRY['version'] == VERSION
assert len(AIRPORTS) == 21 and {a['icao'] for a in AIRPORTS} == ICAOS
assert len({a['id'] for a in AIRPORTS}) == 21
BY_ID = {a['id']: a for a in AIRPORTS}


def sites():
    return {a['id']: {'latitude': a['latitude'], 'longitude': a['longitude']} for a in AIRPORTS}


def daily_rain_observation(features, station, reference):
    """Same-origin ASOS day total, kept separate from forecast amounts."""
    if features is None or not {'STN', 'time', 'RN_DAY'}.issubset(features.columns):
        return None
    rows = features[features.STN.eq(int(station))]
    if len(rows) != 1:
        return None
    row = rows.iloc[0]
    if 'surface_aux_available' in row and row.surface_aux_available != 1:
        return None
    try:
        kst = timezone(timedelta(hours=9))
        origin = datetime.fromisoformat(str(reference))
        observed = datetime.fromisoformat(str(row['time']))
        origin = (origin if origin.tzinfo else origin.replace(tzinfo=kst)).astimezone(kst)
        observed = (observed if observed.tzinfo else observed.replace(tzinfo=kst)).astimezone(kst)
        amount = float(row.get('observed_day_rain_mm', row['RN_DAY']))
        if origin != observed or not math.isfinite(amount) or amount < 0:
            return None
        # At exactly00:00 the new day's accumulation interval has zero length.
        return 0.0 if origin.hour == origin.minute == origin.second == 0 else round(amount, 3)
    except (TypeError, ValueError, OverflowError):
        return None


def decorate(result, features=None):
    if set(result['forecasts']) != set(BY_ID):
        raise ValueError('Forecast targets must remain the 21 fixed targets')
    result['target_registry_version'] = VERSION
    result['station_names'] = {a['id']: a['name'] for a in AIRPORTS}
    result['default_station'] = REGISTRY['default_airport']
    for key, forecast in result['forecasts'].items():
        airport = BY_ID[key]
        forecast['airport_icao'] = airport['icao']
        forecast['surface_input_kind'] = 'nearby_asos_auxiliary_not_airport_observation'
        forecast['surface_aux_station'] = airport['surface_aux_station']
        forecast['surface_aux_distance_km'] = airport['surface_aux_distance_km']
        forecast['rain_day_observed_mm'] = daily_rain_observation(features, key, forecast.get('time', result.get('prediction_time')))
        forecast['rain_day_observation_kind'] = 'nearby_asos_auxiliary_not_airport_observation'
        if features is not None and 'surface_aux_available' in features:
            row = features[features.STN.eq(int(key))]
            forecast['surface_input_available'] = bool(row.surface_aux_available.iloc[0])
    return result
