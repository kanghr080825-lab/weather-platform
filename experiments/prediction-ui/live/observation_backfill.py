import datetime as dt
import json
import pathlib
import sqlite3
import subprocess
import sys
import time
import os

import collect_predict as collector
from github_store import GitHubStore
from observation_features import clean_surface, surface_table
from map_observations import coordinates

HERE = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path('backfill-output')
OUT.mkdir(exist_ok=True)
collector.OUT = OUT
(OUT/'raw').mkdir(exist_ok=True)
def fetch_retry(kind, endpoint, params, limit):
    for attempt in range(5):
        try:
            return collector.fetch(kind, endpoint, params, limit)
        except collector.ProviderError:
            if attempt == 4:
                raise
            time.sleep(15 * (2 ** attempt))

# Merge downloaded observations into the verified shared observation database.
def main():
    store = GitHubStore(json.loads((HERE/'storage-config.json').read_text()), OUT)
    db = store.state/'review'/'observations.sqlite3'
    if os.environ.get('BACKFILL_AUTO') == '1':
        today = dt.datetime.now(collector.KST).replace(hour=0, minute=0, second=0, microsecond=0)
        floor = today - dt.timedelta(days=365)
        end = today
        if db.exists():
            with sqlite3.connect(db) as conn:
                first = conn.execute("SELECT MIN(obs_time) FROM observations_observation WHERE source='ASOS'").fetchone()[0]
            if first:
                earliest = dt.datetime.fromisoformat(first)
                if earliest.tzinfo is None:
                    earliest = earliest.replace(tzinfo=dt.timezone.utc)
                end = min(today, earliest.astimezone(collector.KST).replace(hour=0, minute=0, second=0, microsecond=0))
        start = max(floor, end-dt.timedelta(days=7))
        from db_maintenance import backfill_allowed
        if start >= end or not backfill_allowed(db, start):
            print('Historical backfill stopped: one-year boundary or free storage budget reached', flush=True)
            store.export_checkpoint()
            return
    else:
        start = dt.datetime.fromisoformat(os.environ['BACKFILL_START']).replace(tzinfo=collector.KST)
        end = dt.datetime.fromisoformat(os.environ['BACKFILL_END']).replace(tzinfo=collector.KST)
    positions = fetch_retry('station_coordinates','https://apihub.kma.go.kr/api/typ01/url/stn_inf.php',{'inf':'SFC','stn':'0','tm':start.strftime('%Y%m%d%H%M'),'help':'1'},4*1024**2)
    station_positions = coordinates(positions)
    print('Station catalog ready:', len(station_positions), flush=True)
    if not station_positions:
        raise RuntimeError('Empty station coordinate catalog')
    cursor = start
    while cursor < end:
        stop = min(cursor + dt.timedelta(days=7), end)
        params = {'tm1': (cursor-dt.timedelta(hours=1)).strftime('%Y%m%d%H%M'), 'tm2': (stop-dt.timedelta(hours=1)).strftime('%Y%m%d%H%M'), 'stn':'0','help':'1'}
        print('Requesting ASOS:', params, flush=True)
        raw = fetch_retry('ASOS','https://apihub.kma.go.kr/api/typ01/url/kma_sfctm3.php',params,16*1024**2)
        surface = clean_surface(surface_table(raw))
        import pandas as pd
        times = pd.to_datetime(surface['time'])
        if times.dt.tz is None:
            times = times.dt.tz_localize('Asia/Seoul')
        surface = surface[(times >= cursor) & (times < stop)]
        expected = int((stop-cursor).total_seconds()/3600)
        if surface['time'].nunique() != expected:
            raise RuntimeError(f'Incomplete hourly coverage: {surface["time"].nunique()}/{expected}')
        from observation_db import ingest
        summary = ingest(db, surface, station_positions)
        if not summary['rows_processed']:
            raise RuntimeError('No observations saved for '+str(cursor))
        print(json.dumps(summary),flush=True)
        cursor = stop
        time.sleep(2)
    with sqlite3.connect(db) as conn:
        assert conn.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        print('Verified shared observation rows:',conn.execute('SELECT COUNT(*) FROM observations_observation').fetchone()[0],flush=True)
    store.export_checkpoint()
    (OUT/'observation-db-ready').write_text('saved')

if __name__ == '__main__':
    main()
