import datetime as dt
import pathlib
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from observation_db import ingest


class ObservationDatabaseTest(unittest.TestCase):
    def test_wrapper_exports_only_after_database_save_and_reports_failures(self):
        import pipeline_with_db as runner
        from github_store import GitHubStore
        with tempfile.TemporaryDirectory() as directory:
            store = GitHubStore({}, directory, restore=False)
            with patch.object(runner, 'original_execute', return_value={'status': 'success'}), patch.object(
                runner, 'ingest_output', return_value={'status': 'saved', 'total_observations': 2},
            ) as ingest_mock:
                result = runner.execute({'id': 'test'}, store=store, out=directory)
                self.assertEqual(result['observation_database']['total_observations'], 2)
                ingest_mock.assert_called_once()
                self.assertTrue((pathlib.Path(directory)/'checkpoint.zip').exists())
            with patch.object(runner, 'original_execute', return_value={'status': 'success'}), patch.object(
                runner, 'ingest_output', side_effect=ValueError('invalid coordinates'),
            ), patch.object(store, 'export_checkpoint') as export:
                with self.assertRaises(ValueError):
                    runner.execute({'id': 'test'}, store=store, out=directory)
                export.assert_not_called()

    def test_upsert_nulls_units_station_identity_and_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)/'state'/'review'/'observations.sqlite3'
            positions = {108: {'latitude': 37.57, 'longitude': 126.97}}
            frame = pd.DataFrame([
                {'STN': 108, 'time': '2026-11-30 10:00', 'TA': -9., 'TD': -12.,
                 'HM': 40., 'WD': 18., 'WS': 2., 'RN': float('nan')},
                {'STN': 999, 'time': '2026-11-30 10:00', 'RN': 0.},
            ])
            result = ingest(path, frame, positions)
            self.assertEqual(result['total_observations'], 1)
            self.assertEqual(result['rows_skipped_no_coordinates'], 1)
            self.assertEqual(result['latest_observation_utc'], '2026-11-30T01:00:00+00:00')
            with closing(sqlite3.connect(path)) as db:
                row = db.execute('SELECT temperature_c, precip_mm, wind_dir, wind_speed_kt FROM observations_observation').fetchone()
                self.assertEqual(row[:3], (-9., None, 180))
                self.assertAlmostEqual(row[3], 3.887688)
                self.assertEqual(db.execute('SELECT code, is_airbase, branch FROM core_station').fetchone(), ('KMA-ASOS-108', 0, 'KMA'))
            frame.loc[0, 'RN'] = 0.7
            self.assertEqual(ingest(path, frame, positions)['total_observations'], 1)
            frame.loc[0, 'RN'] = float('nan')
            self.assertEqual(ingest(path, frame, positions)['total_observations'], 1)
            # Round-trip through the actual hashed checkpoint format.
            from github_store import GitHubStore
            store = GitHubStore({}, directory, restore=False)
            archive = store.export_checkpoint().read_bytes()
            path.write_bytes(b'')
            store.import_checkpoint(archive)
            self.assertEqual(ingest(path, frame, positions)['total_observations'], 1)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT precip_mm FROM observations_observation').fetchone()[0], 0.7)
            from django.db import connection
            connection.close()


if __name__ == '__main__':
    unittest.main()
