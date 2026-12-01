# BEGIN: jeraldinekr-max GitHub checkpoint integrity tests
import io
import json
import pathlib
import tempfile
import unittest
import zipfile
from unittest.mock import Mock, patch

from github_store import GitHubStore, CHECKPOINT


class CheckpointTests(unittest.TestCase):
    def test_state_survives_next_runner_and_artifact_wrapper(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            one = GitHubStore({}, first, restore=False)
            one.write('review', 'online-observations.parquet', b'cumulative labels')
            one.write('models', 'accepted.zip', b'accepted model pair')
            one.write('models', 'old.zip', b'old model pair')
            one.write('models', 'current-models.json', json.dumps({'archive_name': 'accepted.zip'}).encode())
            inner = one.export_checkpoint().read_bytes()
            outer = io.BytesIO()
            with zipfile.ZipFile(outer, 'w') as archive:
                archive.writestr('checkpoint.zip', inner)
            two = GitHubStore({}, second, restore=False)
            two.import_checkpoint(outer.getvalue())
            self.assertEqual(two.read('review', 'online-observations.parquet'), b'cumulative labels')
            self.assertEqual(two.read('models', 'accepted.zip'), b'accepted model pair')
            self.assertIsNone(two.read('models', 'old.zip'))

    def test_corruption_and_traversal_do_not_write_files(self):
        for name, expected in [('review/data.parquet', 'bad hash'), ('../outside', 'bad hash')]:
            with tempfile.TemporaryDirectory() as root:
                raw = io.BytesIO()
                with zipfile.ZipFile(raw, 'w') as archive:
                    archive.writestr(name, b'data')
                    archive.writestr('checkpoint.json', json.dumps({'format': 1, 'files': {name: expected}}))
                store = GitHubStore({}, root, restore=False)
                with self.assertRaises(RuntimeError):
                    store.import_checkpoint(raw.getvalue())
                self.assertEqual(list(store.state.glob('*/*')), [])

    def test_cleanup_requires_current_upload_and_keeps_separate_runs(self):
        with tempfile.TemporaryDirectory() as root, patch.dict('os.environ', {'GITHUB_RUN_ID': '5'}):
            store = GitHubStore({}, root, restore=False)
            artifacts = [{'id': i, 'created_at': f'2026-11-01T0{i}:00:00Z', 'workflow_run': {'id': i}} for i in [1, 2, 3, 4, 5]]
            store.artifacts = Mock(return_value=artifacts)
            store.trusted = Mock(return_value=True)
            store.api = Mock(return_value=b'validated elsewhere')
            store.import_checkpoint = Mock()
            store.cleanup()
            deleted = [call.args[0] for call in store.api.call_args_list if call.kwargs.get('method') == 'DELETE']
            self.assertEqual(deleted, ['actions/artifacts/1'])
            store.api.reset_mock()
            with patch.dict('os.environ', {'GITHUB_RUN_ID': '6'}):
                with self.assertRaises(RuntimeError):
                    store.cleanup()
            store.api.assert_not_called()

    def test_repository_and_workflow_provenance_are_required(self):
        with tempfile.TemporaryDirectory() as root:
            store = GitHubStore({}, root, restore=False)
            store.api = Mock(return_value={'path': '.github/workflows/other.yml', 'event': 'push', 'head_repository': {'full_name': store.repo}})
            artifact = {'name': CHECKPOINT, 'workflow_run': {'id': 1, 'head_branch': 'main'}}
            self.assertFalse(store.trusted(artifact))
            store.api.return_value['path'] = '.github/workflows/weather-hourly-plan1.yml'
            self.assertTrue(store.trusted(artifact))
            store.api.return_value['event'] = 'pull_request'
            self.assertFalse(store.trusted(artifact))


if __name__ == '__main__':
    unittest.main()
# END: jeraldinekr-max GitHub checkpoint integrity tests
