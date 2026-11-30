"""Persist collected ASOS windows using the platform's existing Observation model.

This worker database travels inside the verified Actions checkpoint. It is not
the Render demo database. No API requests or airport substitutions occur here.
"""
import math
import pathlib
import sys

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[3]


def initialize(path):
    import django
    from django.conf import settings
    path = pathlib.Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    if not settings.configured:
        settings.configure(
            SECRET_KEY='observation-worker-no-web-server', USE_TZ=True,
            TIME_ZONE='UTC', DEFAULT_AUTO_FIELD='django.db.models.BigAutoField',
            INSTALLED_APPS=['django.contrib.auth', 'django.contrib.contenttypes', 'core', 'observations'],
            DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(path)}},
        )
        django.setup()
    elif pathlib.Path(settings.DATABASES['default']['NAME']).resolve() != path:
        raise RuntimeError('Refusing to write to a different configured database')
    from django.core.management import call_command
    call_command('migrate', interactive=False, verbosity=0, skip_checks=True)


def number(row, name):
    value = row.get(name)
    return float(value) if value is not None and math.isfinite(float(value)) else None


def ingest(path, surface, positions):
    initialize(path)
    from django.db import connection, transaction
    from django.db.models import Max
    from core.models import Station
    from observations.models import Observation
    from observations.qc import run_qc

    if surface.empty or not {'STN', 'time', 'RN'}.issubset(surface.columns):
        raise ValueError('ASOS observation window is empty or has an invalid schema')
    saved = skipped = 0
    with transaction.atomic():
        stations = {}
        for station_id in surface.STN.unique():
            key = int(station_id)
            position = positions.get(key)
            if position is None:
                continue
            # Source codes cannot collide with airport ICAO codes or seeded demo stations.
            station, _ = Station.objects.get_or_create(
                code=f'KMA-ASOS-{key}', defaults={
                    'name': f'ASOS {key}', 'branch': 'KMA', 'is_airbase': False,
                    'lat': position['latitude'], 'lon': position['longitude'],
                },
            )
            stations[key] = station
        if not stations:
            raise ValueError('No collected ASOS stations have verified coordinates')
        for row in surface.to_dict('records'):
            station = stations.get(int(row['STN']))
            if station is None:
                skipped += 1
                continue
            when = pd.Timestamp(row['time'])
            when = when.tz_localize('Asia/Seoul') if when.tzinfo is None else when
            when = when.tz_convert('UTC').to_pydatetime()
            wd, ws = number(row, 'WD'), number(row, 'WS')
            # Cleaned RN is hourly mm, including the collector's winter reconstruction.
            # PA/PS are NOT QNH; VS units and cloud base are not inferred here.
            values = {
                    'wind_dir': round(wd * 10) if wd is not None and 0 < wd <= 36 else None,
                    'wind_speed_kt': ws * 1.943844 if ws is not None else None,
                    'temperature_c': number(row, 'TA'), 'dewpoint_c': number(row, 'TD'),
                    'humidity': number(row, 'HM'), 'precip_mm': number(row, 'RN'),
            }
            existing = Observation.objects.filter(station=station, obs_time=when, source='ASOS').first()
            if existing is not None:
                # A rolling window can lose the preceding hour needed to derive
                # winter rain. Missing later inputs must not erase known values.
                values = {name: getattr(existing, name) if value is None else value
                          for name, value in values.items()}
            candidate = Observation(station=station, obs_time=when, source='ASOS', **values)
            run_qc(candidate)
            values['qc_flag'] = candidate.qc_flag
            values['qc_notes'] = ('KMA ASOS; cleaned hourly RN; ' + candidate.qc_notes)[:200]
            Observation.objects.update_or_create(
                station=station, obs_time=when, source='ASOS', defaults=values,
            )
            saved += 1
        latest = Observation.objects.aggregate(latest=Max('obs_time'))['latest']
        summary = {
            'status': 'saved', 'rows_processed': saved, 'rows_skipped_no_coordinates': skipped,
            'total_observations': Observation.objects.count(),
            'total_stations': Station.objects.filter(code__startswith='KMA-ASOS-').count(),
            'latest_observation_utc': latest.isoformat() if latest else None,
            'storage': 'verified GitHub Actions checkpoint: review/observations.sqlite3',
            'render_database_synced': False,
        }
    connection.close()
    return summary


def ingest_output(path, out):
    from map_observations import coordinates
    out = pathlib.Path(out)
    positions = coordinates((out/'raw'/'station-coordinates.txt').read_bytes())
    return ingest(path, pd.read_parquet(out/'surface-window.parquet'), positions)
