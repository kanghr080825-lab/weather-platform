"""Save real ASOS observations durably before attempting radar/lightning inference.

The two earlier pipeline entry points remain available for rollback.
"""
import base64
import datetime as dt
import sqlite3
import json
import os
import pathlib

import pipeline
from observation_db import ingest_output
from observation_extensions import initialize as initialize_extensions, capture
from observation_features import clean_surface, surface_table

original_execute = pipeline.execute


def collect_observations(request, out, path):
    collector = pipeline.collector
    anchor = dt.datetime.fromisoformat(request['requested_at']).astimezone(collector.KST)
    if not request.get('historical') and abs((dt.datetime.now(collector.KST)-anchor).total_seconds()) > 900:
        raise collector.ProviderError('Request expired; click latest again')
    anchor = anchor.replace(minute=0, second=0, microsecond=0)
    start = min(anchor-dt.timedelta(hours=10), anchor.replace(hour=0))
    cache = {}

    def fetch(kind, endpoint, params, limit):
        raw = collector.fetch(kind, endpoint, params, limit)
        cache[(kind, endpoint, json.dumps(params, sort_keys=True))] = raw
        return raw

    import pandas as pd
    from observation_extensions import utc
    path.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE IF NOT EXISTS asos_model_inputs (observed_at TEXT, station INTEGER, payload TEXT NOT NULL, dry_confirmed INTEGER NOT NULL, PRIMARY KEY(observed_at,station))')
        db.execute('CREATE TABLE IF NOT EXISTS asos_input_hours (observed_at TEXT PRIMARY KEY)')
        hours = pd.date_range(start,anchor,freq='h')
        known = {r[0] for r in db.execute('SELECT observed_at FROM asos_input_hours')}
        missing = [h for h in hours if utc(h) not in known]
        if missing:
            raw = fetch('ASOS', 'https://apihub.kma.go.kr/api/typ01/url/kma_sfctm3.php',
                        {'tm1': missing[0].strftime('%Y%m%d%H%M'), 'tm2': missing[-1].strftime('%Y%m%d%H%M'), 'stn':'0','help':'1'},16*1024**2)
            table = surface_table(raw)
            dry = int(table.attrs['IR3_CONFIRMED_DRY'])
            for stamp, group in table.groupby('time'):
                for row in group.drop(columns=['time']).to_dict('records'):
                    db.execute('INSERT OR REPLACE INTO asos_model_inputs VALUES(?,?,?,?)',(utc(stamp),int(row['STN']),json.dumps(row),dry))
                db.execute('INSERT OR IGNORE INTO asos_input_hours VALUES(?)',(utc(stamp),))
        rows = db.execute('SELECT payload,dry_confirmed FROM asos_model_inputs WHERE observed_at>=? AND observed_at<=? ORDER BY observed_at,station',(utc(start),utc(anchor))).fetchall()
    if not rows: raise RuntimeError('ASOS model input DB empty')
    table = pd.DataFrame([json.loads(r[0]) for r in rows])
    table['time'] = pd.to_datetime(table.TM.astype('int64').astype(str),format='%Y%m%d%H%M')
    table.attrs['IR3_CONFIRMED_DRY'] = all(r[1] for r in rows)
    if not set(hours.tz_localize(None)).issubset(set(table.time)):
        raise RuntimeError('ASOS model input hours missing')
    clean_surface(table).to_parquet(out/'surface-window.parquet',index=False)
    print(json.dumps({'asos_db_hours':len(hours),'api_missing_hours':len(missing)}),flush=True)
    positions = fetch('station_coordinates', 'https://apihub.kma.go.kr/api/typ01/url/stn_inf.php',
                      {'inf': 'SFC', 'stn': '0', 'tm': anchor.strftime('%Y%m%d%H%M'), 'help': '1'}, 4*1024**2)
    (out/'raw'/'station-coordinates.txt').write_bytes(positions)
    return cache


def execute(request, store=None, out=None):
    config = json.loads((pipeline.HERE/'storage-config.json').read_text())
    out = pathlib.Path(out) if out is not None else pathlib.Path(os.environ.get('WEATHER_OUTPUT_ROOT', 'live-output'))
    (out/'raw').mkdir(parents=True, exist_ok=True)
    pipeline.collector.OUT = out
    store = store or pipeline.GitHubStore(config, out, restore=os.environ.get('WEATHER_DB_PHASE') != 'predict')
    marker = out/'observation-db-ready'
    if os.environ.get('WEATHER_DB_PHASE') != 'predict':
        marker.unlink(missing_ok=True)
    phase = os.environ.get('WEATHER_DB_PHASE', 'all')
    if phase == 'predict':
        request = json.loads((out/'observation-request.json').read_text())
        summary = json.loads((out/'observation-db-status.json').read_text())
        cache = {tuple(key): base64.b64decode(value) for key, value in json.loads((out/'observation-cache.json').read_text())}
        if not marker.is_file() or summary['total_observations'] <= 0:
            raise RuntimeError('Observation checkpoint not ready')
    else:
        cache = collect_observations(request, out, store.state/'review'/'observations.sqlite3')
        summary = ingest_output(store.state/'review'/'observations.sqlite3', out)
        initialize_extensions(store.state/'review'/'observations.sqlite3')
        capture(store.state/'review'/'observations.sqlite3', out, pipeline.collector.LEDGER, str(request['id']))
        status = json.dumps(summary, ensure_ascii=False).encode()
        (out/'observation-db-status.json').write_bytes(status)
        store.write(config['review_folder_id'], 'observation-db-status.json', status,
                    'application/json', replace=True, kind='observation-database-status')
        # Make a recoverable checkpoint before any radar/lightning request. The workflow
        # uploads this even when the following prediction stage fails.
        store.export_checkpoint()
        marker.write_text('saved', encoding='utf-8')
        print(json.dumps({'observation_database': summary}, ensure_ascii=False), flush=True)

        if summary['rows_processed'] <= 0:
            raise RuntimeError('No observations saved')
        with sqlite3.connect(store.state/'review'/'observations.sqlite3') as db:
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Observation DB integrity check failed')
        (out/'observation-request.json').write_text(json.dumps(request))
        (out/'observation-cache.json').write_text(json.dumps([[list(key), base64.b64encode(value).decode()] for key, value in cache.items()]))
        if phase == 'observe':
            return {'status': 'success', 'request_id': request['id'], 'observation_database': summary}

    original_fetch = pipeline.collector.fetch

    def cached_fetch(kind, endpoint, params, limit):
        key = (kind, endpoint, json.dumps(params, sort_keys=True))
        if key in cache:
            raw = cache[key]
            if len(raw) > limit:
                raise pipeline.collector.ProviderError('Cached observation exceeds size cap')
            return raw
        return original_fetch(kind, endpoint, params, limit)

    from observation_extensions import utc
    original_lightning = pipeline.collector.load_lightning_window
    original_surface = pipeline.collector.load_surface_window
    observation_path = store.state/'review'/'observations.sqlite3'
    initialize_extensions(observation_path)

    def db_lightning(begin, end):
        with sqlite3.connect(observation_path) as db:
            coverage = db.execute("SELECT event_count FROM lightning_coverage WHERE window_start=? AND window_end=? AND source='KMA'", (utc(begin),utc(end))).fetchone()
            if coverage is not None:
                rows = db.execute("SELECT event_time,longitude,latitude FROM lightning_events WHERE event_time>? AND event_time<=?", (utc(begin),utc(end))).fetchall()
                if len(rows)==coverage[0]:
                    print(json.dumps({'lightning_db_hit':utc(begin)}),flush=True)
                    return [(dt.datetime.fromisoformat(t),lon,lat) for t,lon,lat in rows]
        events = original_lightning(begin,end)
        with sqlite3.connect(observation_path) as db:
            db.executemany('INSERT OR IGNORE INTO lightning_events VALUES(?,?,?)',[(utc(t),lon,lat) for t,lon,lat in events])
            db.execute('INSERT OR REPLACE INTO lightning_coverage VALUES(?,?,?,?)',(utc(begin),utc(end),'KMA',len(set(events))))
        return events

    pipeline.collector.load_surface_window = lambda anchor: __import__('pandas').read_parquet(out/'surface-window.parquet')
    pipeline.collector.fetch = cached_fetch
    pipeline.collector.load_lightning_window = db_lightning
    try:
        result = original_execute(request, store=store, out=out)
    finally:
        pipeline.collector.load_surface_window = original_surface
        pipeline.collector.fetch = original_fetch
        pipeline.collector.load_lightning_window = original_lightning
    capture(store.state/'review'/'observations.sqlite3', out, pipeline.collector.LEDGER, str(request['id']))
    from prediction_db import save
    result['prediction_database'] = save(store.state/'review'/'predictions.sqlite3', request, result)
    print(json.dumps({'prediction_database': result['prediction_database']}), flush=True)
    result['observation_database'] = summary
    store.write(config['review_folder_id'], 'latest-result.json',
                json.dumps(result, ensure_ascii=False).encode(), 'application/json',
                replace=True, kind='latest-prediction')
    store.export_checkpoint()
    return result


if __name__ == '__main__':
    pipeline.execute = execute
    try:
        pipeline.main()
    finally:
        out = pathlib.Path(os.environ.get('WEATHER_OUTPUT_ROOT', 'live-output'))
        if (out/'result.json').exists():
            payload = json.loads((out/'result.json').read_text(encoding='utf-8'))
            print(json.dumps({key: payload[key] for key in ['status', 'message'] if key in payload}, ensure_ascii=False))
