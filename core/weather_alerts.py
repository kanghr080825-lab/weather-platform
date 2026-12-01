"""Internal experimental guidance; never official weather warnings."""
import json
import math
from datetime import timedelta
from functools import lru_cache

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

DEFAULTS = {'rain_caution_mm': 10.0, 'rain_warning_mm': 20.0,
            'lightning_caution': .30, 'lightning_warning': .50}


@lru_cache(maxsize=1)
def registry():
    return json.loads((settings.BASE_DIR / 'experiments/prediction-ui/live/airports.json').read_text(encoding='utf-8'))


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def summarize(result, now=None):
    now = now or timezone.now()
    rules = {**DEFAULTS, **getattr(settings, 'HOME_WEATHER_ALERT_THRESHOLDS', {})}
    if not (0 < rules['rain_caution_mm'] < rules['rain_warning_mm'] and
            0 < rules['lightning_caution'] < rules['lightning_warning'] <= 1):
        raise ValueError('Invalid internal weather alert thresholds')
    output = {'status': 'unavailable', 'alerts': [], 'thresholds': rules,
              'basis': '향후 1시간 예측 · 낙뢰는 공항 주변 50km · 내부 시험 알림',
              'prediction_time': result.get('prediction_time'), 'missing': 0,
              'refresh_failed': bool(result.get('latest_refresh'))}
    try:
        origin = parse_datetime(result.get('prediction_time') or '')
    except (ValueError, TypeError):
        origin = None
    if not origin or timezone.is_naive(origin) or result.get('status') != 'success':
        return output
    if origin > now + timedelta(minutes=5) or now >= origin + timedelta(hours=1):
        output['status'] = 'stale'
        return output
    reg = registry()
    if result.get('target_registry_version') != reg['version']:
        return output
    forecasts = result.get('forecasts', {})
    for airport in reg['airports']:
        f = forecasts.get(airport['id'], {})
        if (f.get('airport_icao') != airport['icao'] or
                not number(f.get('latitude')) or not number(f.get('longitude')) or
                abs(f['latitude']-airport['latitude']) > 1e-6 or
                abs(f['longitude']-airport['longitude']) > 1e-6):
            output['missing'] += 2
            continue
        for kind, key, caution, warning in (
            ('rain', 'rain_amount_mm_60m', rules['rain_caution_mm'], rules['rain_warning_mm']),
            ('lightning', 'probability_60m_within50km', rules['lightning_caution'], rules['lightning_warning']),
        ):
            value = f.get(key)
            if not number(value) or (kind == 'lightning' and value > 1):
                output['missing'] += 1
                continue
            if value >= caution:
                output['alerts'].append({'airport_id': airport['id'], 'airport': airport['name'],
                    'kind': kind, 'level': 'warning' if value >= warning else 'caution', 'value': value})
    output['alerts'].sort(key=lambda a: (a['level'] != 'warning', a['kind'], -a['value'], a['airport_id']))
    output['status'] = 'partial' if output['missing'] else 'ok'
    output['valid_until'] = (origin + timedelta(hours=1)).isoformat()
    return output
