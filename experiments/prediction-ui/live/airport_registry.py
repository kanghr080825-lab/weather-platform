"""User-locked set of 15 airport targets; ASOS inputs are auxiliary, not airport observations."""
import json
from pathlib import Path

VERSION = 'airports-15-v1'
ICAOS = {'RKSI', 'RKSS', 'RKPK', 'RKPC', 'RKTN', 'RKTU', 'RKJB', 'RKNY', 'RKJJ', 'RKPU', 'RKJY', 'RKPS', 'RKTH', 'RKJK', 'RKNW'}
CATALOG_PATH = Path(__file__).with_name('airports.json')
import hashlib
REGISTRY = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
assert hashlib.sha256(json.dumps(REGISTRY, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == 'db5fd3e7f29925354657141bfb65161d04453ee77b295ff69611b53f6db41d8e', 'The user-locked airport catalog changed'
AIRPORTS = REGISTRY['airports']
assert REGISTRY['locked'] and REGISTRY['version'] == VERSION
assert len(AIRPORTS) == 15 and {a['icao'] for a in AIRPORTS} == ICAOS
assert len({a['id'] for a in AIRPORTS}) == 15
BY_ID = {a['id']: a for a in AIRPORTS}


def sites():
    return {a['id']: {'latitude': a['latitude'], 'longitude': a['longitude']} for a in AIRPORTS}


def decorate(result, features=None):
    if set(result['forecasts']) != set(BY_ID):
        raise ValueError('Forecast targets must remain the15 fixed airports')
    result['target_registry_version'] = VERSION
    result['station_names'] = {a['id']: a['name'] for a in AIRPORTS}
    result['default_station'] = REGISTRY['default_airport']
    for key, forecast in result['forecasts'].items():
        airport = BY_ID[key]
        forecast['airport_icao'] = airport['icao']
        forecast['surface_input_kind'] = 'nearby_asos_auxiliary_not_airport_observation'
        forecast['surface_aux_station'] = airport['surface_aux_station']
        forecast['surface_aux_distance_km'] = airport['surface_aux_distance_km']
        if features is not None and 'surface_aux_available' in features:
            row = features[features.STN.eq(int(key))]
            forecast['surface_input_available'] = bool(row.surface_aux_available.iloc[0])
    return result
