"""Free-tier storage upkeep, run by GitHubStore.export_checkpoint before every save.

1. station_map: one lookup from every station code to the fixed targets / ASOS stations.
2. prediction_validation: fill matured forecasts from stored observations (no API calls).
3. Size budgets: when a file exceeds its budget, delete the OLDEST days first until it fits.

Models, accounts and tables without a time column are never deleted.
"""
import datetime as dt
import json
import math
import os
import pathlib
import sqlite3
from contextlib import closing

MIB = 1024**2
# The sum (plus the active model pair) stays below github_store.MAX_BYTES, and small enough for the web server.
BUDGETS = {'observations.sqlite3': 48*MIB, 'predictions.sqlite3': 32*MIB, 'online-observations.parquet': 12*MIB}
LOW_WATER = .85        # delete down to this share, so that not every run has to delete
BACKFILL_SHARE = .70   # stop collecting older history above this share
KEEP_DAYS = 1          # whole days before the newest one that are never deleted
# Bulky values that can be rebuilt; deleted before real observations are touched.
DERIVED = [('radar_features', 'origin_at'), ('satellite_features', 'observed_at'),
           ('asos_model_inputs', 'observed_at'), ('asos_input_hours', 'observed_at')]
TIMED = {'observations.sqlite3': [('observations_observation', 'obs_time'), ('lightning_events', 'event_time'),
                                  ('lightning_coverage', 'window_end'), ('collection_history', 'received_at')],
         'predictions.sqlite3': [('forecast_history', 'window_start')]}


def is_sqlite(path):
    if not path.is_file():
        return False
    with open(path, 'rb') as handle:
        return handle.read(16) == b'SQLite format 3\0'


def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


# ---- 1. station map -------------------------------------------------------------------------
def station_rows(extra=()):
    from airport_registry import AIRPORTS, VERSION
    rows = {a['id']: (a['id'], 'target', a['icao'], a['name'], a['latitude'], a['longitude'],
                      a['surface_aux_station'], a['surface_aux_distance_km'], VERSION) for a in AIRPORTS}
    for number in sorted({a['surface_aux_station'] for a in AIRPORTS} | set(extra)):
        rows.setdefault(str(number), (str(number), 'asos', None, f'ASOS {number}', None, None, number, 0.0, VERSION))
    return list(rows.values())


def write_station_map(path, table=None, column=None):
    with closing(sqlite3.connect(path)) as db, db:
        have, known = tables(db), set()
        if 'core_station' in have:
            for code, in db.execute("SELECT code FROM core_station WHERE code LIKE 'KMA-ASOS-%'"):
                known.add(int(code.rsplit('-', 1)[1]))
        if table in have:
            from airport_registry import BY_ID
            known |= {int(c) for c, in db.execute(f'SELECT DISTINCT {column} FROM {table}') if c.isdigit() and c not in BY_ID}
        db.execute("""CREATE TABLE IF NOT EXISTS station_map(code TEXT PRIMARY KEY,
            kind TEXT NOT NULL CHECK(kind IN ('target','asos')), icao TEXT, name TEXT NOT NULL, latitude REAL, longitude REAL,
            asos_station INTEGER NOT NULL, asos_distance_km REAL NOT NULL, registry_version TEXT NOT NULL)""")
        db.executemany('INSERT OR REPLACE INTO station_map VALUES(?,?,?,?,?,?,?,?,?)', station_rows(known))
        if 'forecast_history' in have:
            # Stops forecasts for codes nobody can identify (a foreign key cannot be added to an existing table).
            db.execute("""CREATE TRIGGER IF NOT EXISTS forecast_station_known BEFORE INSERT ON forecast_history
                WHEN NOT EXISTS (SELECT 1 FROM station_map WHERE code=NEW.station_code)
                BEGIN SELECT RAISE(ABORT, 'Unknown station code'); END""")


# ---- 2. validation --------------------------------------------------------------------------
def parse(value):
    t = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc)


def distance_km(lat1, lon1, lat2, lon2):
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((a-b)/2)**2 + math.cos(a)*math.cos(b)*math.sin(math.radians(lon1-lon2)/2)**2
    return 2*6371.0088*math.asin(math.sqrt(min(1, h)))


def covered(windows, start, end):
    for a, b in windows:  # sorted by start
        if a <= start < b:
            start = b
        if start >= end:
            return True
    return False


BANDS = {'0_30km': lambda d: d <= 30, '30_50km': lambda d: 30 < d <= 50, 'within50km': lambda d: d <= 50}


def verify(predictions, observations, now=None):
    """Fill pending rows. Missing truth stays pending; it is never counted as 'no event'."""
    now = now or dt.datetime.now(dt.timezone.utc)
    ready = now-dt.timedelta(minutes=10)
    with closing(sqlite3.connect(observations)) as db:
        have = tables(db)
        if not {'observations_observation', 'lightning_coverage', 'lightning_events'} <= have:
            return 0
        rain = {}
        for code, when, mm in db.execute("""SELECT s.code, o.obs_time, o.precip_mm FROM observations_observation o
                JOIN core_station s ON s.id=o.station_id
                WHERE o.source='ASOS' AND o.precip_mm IS NOT NULL AND o.precip_mm>=0 AND o.qc_flag<>'fail'"""):
            rain[code, parse(when)] = mm
        windows = sorted((parse(a), parse(b)) for a, b in
                         db.execute("SELECT window_start, window_end FROM lightning_coverage WHERE source='KMA'"))
        strikes = [(parse(t), lon, lat) for t, lon, lat in
                   db.execute('SELECT event_time, longitude, latitude FROM lightning_events')]
    updates, near, ok = [], {}, {}
    with closing(sqlite3.connect(predictions)) as db, db:
        if not {'forecast_history', 'prediction_validation', 'station_map'} <= tables(db):
            return 0
        pending = db.execute("""SELECT f.id, f.kind, f.distance_band, f.horizon_minutes, f.window_start, f.window_end,
                f.probability, f.rain_mm, m.code, m.kind, m.latitude, m.longitude, m.asos_station, m.asos_distance_km
            FROM prediction_validation v JOIN forecast_history f ON f.id=v.forecast_id
            JOIN station_map m ON m.code=f.station_code WHERE v.status='pending'""").fetchall()
        for fid, kind, band, minutes, start, end, p, mm, code, where, lat, lon, asos, km in pending:
            begin, finish = parse(start), parse(end)
            if finish > ready:
                continue
            if kind == 'rain':
                # ASOS gives whole clock hours only, so 30-minute rain cannot be checked.
                if minutes % 60 or begin.minute or begin.second:
                    updates.append(('not_verifiable', None, None, now.isoformat(), None, None, None, fid))
                    continue
                hours = [rain.get((f'KMA-ASOS-{asos}', begin+dt.timedelta(hours=k))) for k in range(1, minutes//60+1)]
                if None in hours:
                    continue
                total = round(sum(hours), 3)
                actual = int(total >= .1)
                # A nearby ASOS is never presented as an observation of the airport itself.
                status = 'verified_auxiliary' if where == 'target' else 'verified'
                source = f'ASOS-{asos} nearby {km:g}km (not airport)' if where == 'target' else f'ASOS-{asos}'
                error = abs(mm-total) if mm is not None else None
            else:
                if (begin, finish) not in ok:
                    ok[begin, finish] = covered(windows, begin, finish)
                if lat is None or not ok[begin, finish]:
                    continue
                key = (code, begin, finish)
                if key not in near:
                    near[key] = [distance_km(lat, lon, y, x) for t, x, y in strikes
                                 if begin < t <= finish and abs(y-lat) < .5 and abs(x-lon) < .7]
                actual, status, source = int(any(map(BANDS[band], near[key]))), 'verified', 'KMA lightning'
                total = error = None
            updates.append((status, total, actual, now.isoformat(), source, (p-actual)**2, error, fid))
        db.executemany("""UPDATE prediction_validation SET status=?, actual_rain_mm=?, actual_occurrence=?, verified_at=?,
            source=?, brier_error=?, absolute_error_mm=? WHERE forecast_id=? AND status='pending'""", updates)
    return sum(u[0].startswith('verified') for u in updates)


# ---- 3. size budgets ------------------------------------------------------------------------
def used_bytes(db):
    pages, free, size = (db.execute(f'PRAGMA {p}').fetchone()[0] for p in ('page_count', 'freelist_count', 'page_size'))
    return (pages-free)*size


def days(db, specs):
    found = set()
    for table, column in specs:
        found |= {r[0] for r in db.execute(f'SELECT DISTINCT substr({column},1,10) FROM {table} WHERE {column} IS NOT NULL')}
    return sorted(found)


def delete_through(db, specs, day, have, deleted):
    if 'forecast_history' in have and 'prediction_validation' in have:
        db.execute("""DELETE FROM prediction_validation WHERE forecast_id IN
            (SELECT id FROM forecast_history WHERE substr(window_start,1,10)<=?)""", (day,))
    for table, column in specs:
        n = db.execute(f'DELETE FROM {table} WHERE substr({column},1,10)<=?', (day,)).rowcount
        deleted[table] = deleted.get(table, 0)+n
    if 'forecast_history' in have and 'prediction_runs' in have:
        db.execute("""DELETE FROM prediction_runs WHERE NOT EXISTS
            (SELECT 1 FROM forecast_history f WHERE f.run_id=prediction_runs.run_id)""")


def prune_database(path, budget):
    """Delete the oldest UTC days on a copy, then swap it in. Returns None when nothing was needed."""
    before, copy, deleted = path.stat().st_size, path.with_suffix('.prune'), {}
    if before <= budget:
        return None
    copy.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
    try:
        with closing(sqlite3.connect(copy)) as db:
            have = tables(db)
            derived = [s for s in DERIVED if s[0] in have]
            regular = [s for s in TIMED[path.name] if s[0] in have]
            for final, specs in ((False, derived), (True, derived+regular)):
                for day in days(db, specs):
                    newest = days(db, derived+regular)[-1]
                    protected = (dt.date.fromisoformat(newest)-dt.timedelta(days=KEEP_DAYS)).isoformat()
                    if day >= protected or used_bytes(db) <= budget*LOW_WATER:
                        break
                    with db:
                        delete_through(db, specs, day, have if final else set(), deleted)
                        if final:
                            db.execute("""CREATE TABLE IF NOT EXISTS storage_retention(
                                id INTEGER PRIMARY KEY CHECK(id=1), deleted_through TEXT NOT NULL)""")
                            db.execute('INSERT OR REPLACE INTO storage_retention VALUES(1,?)', (day,))
            db.execute('VACUUM')
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Pruned database failed its integrity check; original kept')
        if copy.stat().st_size > budget:
            raise RuntimeError(f'{path.name} cannot be reduced to its storage budget')
        os.replace(copy, path)
    finally:
        copy.unlink(missing_ok=True)
    return {'file': path.name, 'before': before, 'after': path.stat().st_size, 'deleted': deleted}


def prune_parquet(path, budget):
    """Same rule for the training state: drop the oldest days of rows."""
    before = path.stat().st_size
    if before <= budget:
        return None
    import pandas as pd
    frame = pd.read_parquet(path)
    when = pd.to_datetime(frame['time']).dt.normalize()
    temporary = path.with_suffix('.prune')
    try:
        while True:
            dates = sorted(when.unique())
            spare = len(dates)-KEEP_DAYS-1
            if spare < 1:
                raise RuntimeError(f'{path.name} cannot be reduced to its storage budget')
            keep = when >= dates[max(1, min(spare, len(dates)//10))]
            frame, when = frame[keep], when[keep]
            frame.to_parquet(temporary, index=False)
            if temporary.stat().st_size <= budget*LOW_WATER:
                os.replace(temporary, path)
                return {'file': path.name, 'before': before, 'after': path.stat().st_size, 'rows': len(frame)}
    finally:
        temporary.unlink(missing_ok=True)


def maintain(state, budgets=None, now=None):
    review = pathlib.Path(state)/'review'
    observations, predictions = review/'observations.sqlite3', review/'predictions.sqlite3'
    try:  # bookkeeping must never block saving collected data
        if is_sqlite(observations):
            write_station_map(observations)
        if is_sqlite(predictions):
            write_station_map(predictions, 'forecast_history', 'station_code')
            if is_sqlite(observations):
                print(json.dumps({'forecasts_verified': verify(predictions, observations, now)}), flush=True)
    except Exception as exc:
        print(json.dumps({'maintenance_skipped': type(exc).__name__}), flush=True)
    reports = []
    for name, budget in (budgets or BUDGETS).items():
        path = review/name
        if is_sqlite(path):
            report = prune_database(path, budget)
        elif name.endswith('.parquet') and path.is_file():
            report = prune_parquet(path, budget)
        else:
            continue
        if report:
            reports.append(report)
            print(json.dumps({'storage_pruned': report}), flush=True)
    return reports


def backfill_allowed(path, start):
    """Older history is pointless once the budget fills up: it would be deleted again."""
    path = pathlib.Path(path)
    if not is_sqlite(path):
        return True
    with closing(sqlite3.connect(path)) as db:
        if used_bytes(db) >= BUDGETS['observations.sqlite3']*BACKFILL_SHARE:
            return False
        if 'storage_retention' in tables(db):
            row = db.execute('SELECT deleted_through FROM storage_retention').fetchone()
            return row is None or start.astimezone(dt.timezone.utc).date().isoformat() > row[0]
    return True
