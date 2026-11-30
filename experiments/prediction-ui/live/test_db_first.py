import pathlib
import tempfile
import unittest
from unittest.mock import patch

import pipeline_db_first as runner
from github_store import GitHubStore


class DatabaseFirstTests(unittest.TestCase):
    def test_saved_checkpoint_survives_prediction_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            out = pathlib.Path(directory)
            store = GitHubStore({}, out, restore=False)
            order = []

            def save(path, output):
                order.append('database')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'fixture-database')
                return {'status': 'saved', 'total_observations': 2}

            def predict(*args, **kwargs):
                order.append('prediction')
                self.assertTrue((out/'observation-db-ready').exists())
                self.assertTrue((out/'checkpoint.zip').exists())
                raise runner.pipeline.collector.ProviderError('radar: HTTP 429')

            original_fetch = runner.pipeline.collector.fetch
            with patch.object(runner, 'collect_observations', return_value={}), patch.object(
                runner, 'ingest_output', side_effect=save,
            ), patch.object(runner, 'original_execute', side_effect=predict):
                with self.assertRaises(runner.pipeline.collector.ProviderError):
                    runner.execute({}, store=store, out=out)
            self.assertEqual(order, ['database', 'prediction'])
            self.assertIs(runner.pipeline.collector.fetch, original_fetch)
            import zipfile
            with zipfile.ZipFile(out/'checkpoint.zip') as archive:
                self.assertEqual(archive.read('review/observations.sqlite3'), b'fixture-database')

    def test_failed_database_never_starts_prediction_or_sets_ready(self):
        with tempfile.TemporaryDirectory() as directory:
            store = GitHubStore({}, directory, restore=False)
            with patch.object(runner, 'collect_observations', return_value={}), patch.object(
                runner, 'ingest_output', side_effect=ValueError('invalid ASOS'),
            ), patch.object(runner, 'original_execute') as predict:
                with self.assertRaises(ValueError):
                    runner.execute({}, store=store, out=directory)
                predict.assert_not_called()
                self.assertFalse((pathlib.Path(directory)/'observation-db-ready').exists())

    def test_success_reuses_collected_api_response(self):
        import json
        key = ('ASOS', 'endpoint', json.dumps({'stn': '0'}, sort_keys=True))
        with tempfile.TemporaryDirectory() as directory:
            store = GitHubStore({}, directory, restore=False)

            def predict(*args, **kwargs):
                self.assertEqual(runner.pipeline.collector.fetch('ASOS', 'endpoint', {'stn': '0'}, 10), b'cached')
                return {'status': 'success'}

            with patch.object(runner, 'collect_observations', return_value={key: b'cached'}), patch.object(
                runner, 'ingest_output', return_value={'status': 'saved'},
            ), patch.object(runner, 'original_execute', side_effect=predict), patch.object(
                runner.pipeline.collector, 'fetch', side_effect=AssertionError('duplicate request'),
            ):
                self.assertEqual(runner.execute({}, store=store, out=directory)['observation_database']['status'], 'saved')


if __name__ == '__main__':
    unittest.main()
