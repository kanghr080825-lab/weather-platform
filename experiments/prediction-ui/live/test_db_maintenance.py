import datetime as dt
import gc
import pathlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

import pandas as pd

import db_maintenance as m
import github_store
from airport_registry import BY_ID
from github_store import GitHubStore
import prediction_db

UTC = dt.timezone.utc


def save(*args):
    # prediction_db leaves its connection open, which blocks file replacement on Windows only.
    try:
        return prediction_db.save(*args)
    finally:
        gc.collect()


T0 = dt.datetime(2026, 11, 20, tzinfo=UTC)
OBS_SCHEMA = """
CREATE TABLE core_station(id INTEGER PRIMARY KEY, code TEXT UNIQUE);
CREATE TABLE observations_observation(id INTEGER PRIMARY KEY, station_id INTEGER, obs_time TEXT, source TEXT, precip_mm REAL, qc_flag TEXT);
CREATE TABLE lightning_events(event_time TEXT, longitude REAL, latitude REAL);
CREATE TABLE lightning_coverage(window_start TEXT, window_end TEXT, source TEXT, event_count INTEGER);
CREATE TABLE radar_features(station_code TEXT, origin_at TEXT, feature TEXT, value REAL, source TEXT);
CREATE TABLE auth_user(id INTEGER PRIMARY KEY, name TEXT);
INSERT INTO auth_user VALUES(1,'keep');
"""


def forecast(p=.2):
    out = {}
    for n in (30, 60, 120, 240):
        out[f'rain_probability_{n}m'], out[f'rain_amount_mm_{n}m'] = p, 1.5
        for band in m.BANDS:
            out[f'probability_{n}m_{band}'] = p
    return out


def result(when, stations):
    return {'status': 'success', 'calculated_at': when.isoformat(), 'prediction_time': when.isoformat(),
            'model_version': 'v', 'forecasts': {s: forecast() for s in stations}}


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.state = pathlib.Path(directory.name)/'state'
        (self.state/'review').mkdir(parents=True)
        self.obs = self.state/'review'/'observations.sqlite3'
        self.pred = self.state/'review'/'predictions.sqlite3'
        with closing(sqlite3.connect(self.obs)) as db, db:
            db.executescript(OBS_SCHEMA)

    def query(self, path, sql, *args):
        with closing(sqlite3.connect(path)) as db, db:
            return db.execute(sql, args).fetchall()

    def test_station_map_covers_targets_and_blocks_unknown_codes(self):
        save(self.pred, {'id': 'a'}, result(T0, ['9001', '159']))
        m.maintain(self.state)
        rows = dict(self.query(self.pred, 'SELECT code, kind FROM station_map'))
        self.assertEqual({k for k, v in rows.items() if v == 'target'}, set(BY_ID))
        self.assertEqual(rows['159'], 'asos')
        with self.assertRaises(sqlite3.IntegrityError):
            save(self.pred, {'id': 'b'}, result(T0, ['99999']))
        save(self.pred, {'id': 'c'}, result(T0, ['9106']))
        self.assertEqual(self.query(self.pred, "SELECT COUNT(*) FROM forecast_history WHERE run_id='b'"), [(0,)])

    def test_validation_uses_only_complete_truth(self):
        save(self.pred, {'id': 'a'}, result(T0, ['9001']))
        a = BY_ID['9001']
        with closing(sqlite3.connect(self.obs)) as db, db:
            db.execute('INSERT INTO core_station VALUES(1,?)', (f"KMA-ASOS-{a['surface_aux_station']}",))
            for h, mm in ((1, .5), (2, 0.)):  # hours 3 and 4 are missing
                db.execute("INSERT INTO observations_observation VALUES(NULL,1,?,'ASOS',?,'suspect')",
                           ((T0+dt.timedelta(hours=h)).strftime('%Y-%m-%d %H:%M:%S'), mm))
            db.execute("INSERT INTO lightning_coverage VALUES(?,?,'KMA',1)", (T0.isoformat(), (T0+dt.timedelta(hours=1)).isoformat()))
            # About 39 km away at +40 minutes.
            db.execute('INSERT INTO lightning_events VALUES(?,?,?)',
                       ((T0+dt.timedelta(minutes=40)).isoformat(), a['longitude'], a['latitude']+.35))
        m.maintain(self.state, now=T0+dt.timedelta(minutes=65))  # inside the 10 minute delay: the hour is not final
        self.assertEqual(self.query(self.pred, "SELECT COUNT(*) FROM prediction_validation v JOIN forecast_history f ON f.id=v.forecast_id WHERE f.horizon_minutes=60 AND v.status<>'pending'"), [(0,)])
        m.maintain(self.state, now=T0+dt.timedelta(hours=9))
        rows = {(k, b, n): (s, r, o, round(e, 4) if e is not None else None) for k, b, n, s, r, o, e in self.query(
            self.pred, """SELECT f.kind,f.distance_band,f.horizon_minutes,v.status,v.actual_rain_mm,v.actual_occurrence,v.brier_error
                FROM forecast_history f JOIN prediction_validation v ON v.forecast_id=f.id""")}
        self.assertEqual(rows['rain', 'station', 30][0], 'not_verifiable')
        self.assertEqual(rows['rain', 'station', 60], ('verified_auxiliary', .5, 1, .64))
        self.assertEqual(rows['rain', 'station', 120][:3], ('verified_auxiliary', .5, 1))
        self.assertEqual(rows['rain', 'station', 240], ('pending', None, None, None))
        self.assertEqual(rows['lightning', 'within50km', 30][2], 0)
        self.assertEqual(rows['lightning', 'within50km', 60][2], 1)
        self.assertEqual(rows['lightning', '30_50km', 60][2], 1)
        self.assertEqual(rows['lightning', '0_30km', 60][2], 0)
        self.assertEqual(rows['lightning', 'within50km', 120][0], 'pending')

    def fill(self, days, radar=0):
        with closing(sqlite3.connect(self.obs)) as db, db:
            for d in range(days):
                stamp = (T0+dt.timedelta(days=d)).strftime('%Y-%m-%d')
                db.executemany("INSERT INTO observations_observation VALUES(NULL,1,?,'ASOS',0,'pass')", [(stamp+' 01:00:00',)]*2000)
                db.executemany('INSERT INTO radar_features VALUES(?,?,?,?,?)', [('9001', stamp+'T01:00:00+00:00', 'x'*40, 1., 's')]*radar)

    def test_nothing_is_deleted_within_budget(self):
        self.fill(5)
        self.assertEqual(m.maintain(self.state), [])
        self.assertEqual(self.query(self.obs, 'SELECT COUNT(*) FROM observations_observation'), [(10000,)])

    def test_derived_data_goes_first_then_oldest_days(self):
        self.fill(10, radar=2000)
        size = self.obs.stat().st_size
        m.prune_database(self.obs, int(size*.8))
        self.assertEqual(self.query(self.obs, 'SELECT COUNT(*) FROM observations_observation'), [(20000,)])
        first = self.query(self.obs, 'SELECT MIN(origin_at) FROM radar_features')[0][0]
        self.assertGreater(first[:10], '2026-11-20')
        budget = int(size*.4)
        m.prune_database(self.obs, budget)
        self.assertLessEqual(self.obs.stat().st_size, budget)
        kept = [r[0] for r in self.query(self.obs, 'SELECT DISTINCT substr(obs_time,1,10) FROM observations_observation ORDER BY 1')]
        self.assertEqual(kept[-1], '2026-11-29')
        expected = [(dt.date.fromisoformat(kept[0])+dt.timedelta(days=k)).isoformat() for k in range(len(kept))]
        self.assertEqual(kept, expected)  # only a contiguous newest part is left
        self.assertGreater(kept[0], '2026-11-20')
        self.assertEqual(self.query(self.obs, 'SELECT * FROM auth_user'), [(1, 'keep')])
        self.assertFalse(m.backfill_allowed(self.obs, T0))
        self.assertTrue(m.backfill_allowed(self.obs, T0+dt.timedelta(days=9)))

    def test_impossible_budget_keeps_the_original_file(self):
        self.fill(3)
        before = self.obs.read_bytes()
        with self.assertRaises(RuntimeError):
            m.prune_database(self.obs, 8192)
        self.assertEqual(self.obs.read_bytes(), before)
        self.assertEqual([p.name for p in self.obs.parent.glob('*.prune')], [])

    def test_forecast_rows_validation_and_runs_are_deleted_together(self):
        for d in range(12):
            save(self.pred, {'id': f'r{d}'}, result(T0+dt.timedelta(days=d), list(BY_ID)))
        budget = int(self.pred.stat().st_size*.6)
        m.maintain(self.state, {'predictions.sqlite3': budget}, now=T0)
        self.assertLessEqual(self.pred.stat().st_size, budget)
        n = self.query(self.pred, 'SELECT COUNT(*) FROM forecast_history')[0][0]
        self.assertEqual(self.query(self.pred, 'SELECT COUNT(*) FROM prediction_validation'), [(n,)])
        runs = [r[0] for r in self.query(self.pred, 'SELECT run_id FROM prediction_runs ORDER BY origin_at')]
        self.assertEqual(n, len(runs)*336)
        self.assertEqual(runs[-1], 'r11')
        self.assertNotIn('r0', runs)
        self.assertEqual(self.query(self.pred, 'PRAGMA foreign_key_check'), [])
        self.assertTrue(m.backfill_allowed(self.pred, T0+dt.timedelta(days=20)))

    def test_training_state_keeps_newest_days(self):
        import random
        path = self.state/'review'/'online-observations.parquet'
        pd.DataFrame({'time': [pd.Timestamp('2026-11-01')+pd.Timedelta(hours=h) for h in range(24*20)],
                      **{f'f{k}': [random.random() for _ in range(480)] for k in range(40)}}).to_parquet(path, index=False)
        budget = path.stat().st_size//2
        m.maintain(self.state, {path.name: budget})
        kept = pd.read_parquet(path)
        self.assertLessEqual(path.stat().st_size, budget)
        self.assertEqual(kept.time.max(), pd.Timestamp('2026-11-20 23:00'))
        self.assertGreater(kept.time.min(), pd.Timestamp('2026-11-01'))

    def test_budgets_leave_room_below_the_hard_limit(self):
        self.assertLess(sum(m.BUDGETS.values()), github_store.MAX_BYTES-16*m.MIB)


class BackupTests(unittest.TestCase):
    def artifacts(self, count, size=1):
        out = []
        for run in range(count, 0, -1):  # two runs per day, two snapshots per run
            day = dt.date(2026, 11, 1)+dt.timedelta(days=run//2)
            out += [{'id': run*10+k, 'created_at': f'{day}T{run%2*12:02d}:0{k}:00Z', 'size_in_bytes': size,
                     'workflow_run': {'id': run}} for k in (1, 0)]
        return out

    def test_backups_span_different_runs_and_days(self):
        runs = [a['workflow_run']['id'] for a in GitHubStore.backups(self.artifacts(40))]
        self.assertEqual(runs[:4], [40, 40, 39, 38])
        self.assertEqual(len(set(runs)), github_store.KEEP_RUNS+github_store.KEEP_DAILY)

    def test_total_size_is_bounded_but_two_runs_always_stay(self):
        self.assertEqual({a['workflow_run']['id'] for a in GitHubStore.backups(self.artifacts(9, 300*m.MIB))}, {9, 8})
        kept = GitHubStore.backups(self.artifacts(40, 60*m.MIB))
        self.assertLessEqual(sum(a['size_in_bytes'] for a in kept), github_store.KEEP_BYTES)

    def test_cleanup_deletes_only_surplus_and_never_the_newest(self):
        with tempfile.TemporaryDirectory() as root:
            store, deleted = GitHubStore({}, root, restore=False), []
            listed = self.artifacts(12)
            with patch.object(store, 'artifacts', return_value=listed), patch.object(store, 'trusted', return_value=True), \
                    patch.object(store, 'import_checkpoint'), \
                    patch.object(store, 'api', side_effect=lambda p, binary=False, method='GET': deleted.append(p) if method == 'DELETE' else b''):
                with patch.dict('os.environ', {'GITHUB_RUN_ID': '11'}), self.assertRaises(RuntimeError):
                    store.cleanup()
                self.assertEqual(deleted, [])
                store.cleanup(require_current=False)
            kept = {a['id'] for a in GitHubStore.backups(listed)}
            self.assertEqual({int(p.rsplit('/', 1)[1]) for p in deleted}, {a['id'] for a in listed}-kept)
            self.assertIn(listed[0]['id'], kept)

    def test_unverifiable_newest_backup_deletes_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            store, deleted = GitHubStore({}, root, restore=False), []
            with patch.object(store, 'artifacts', return_value=self.artifacts(12)), patch.object(store, 'trusted', return_value=True), \
                    patch.object(store, 'import_checkpoint', side_effect=RuntimeError('hash')), \
                    patch.object(store, 'api', side_effect=lambda p, binary=False, method='GET': deleted.append(p) if method == 'DELETE' else b''):
                with self.assertRaises(RuntimeError):
                    store.cleanup(require_current=False)
            self.assertEqual(deleted, [])

    def test_checkpoint_round_trip_and_tampering(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first, second = GitHubStore({}, a, restore=False), GitHubStore({}, b, restore=False)
            first.write('review', 'latest-result.json', b'{}')
            raw = first.export_checkpoint().read_bytes()
            second.import_checkpoint(raw)
            self.assertEqual(second.read('review', 'latest-result.json'), b'{}')
            import io
            import zipfile
            bad = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(bad, 'w') as dst:
                for n in src.namelist():
                    dst.writestr(n, b'[]' if n.startswith('review/') else src.read(n))
            with self.assertRaises(RuntimeError):
                second.import_checkpoint(bad.getvalue())
            self.assertEqual(second.read('review', 'latest-result.json'), b'{}')


if __name__ == '__main__':
    unittest.main()
