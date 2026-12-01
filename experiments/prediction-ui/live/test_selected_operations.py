import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import zipfile

import install_selected_rain as installer
from prediction_status_summary import summary
from verify_observation_checkpoint import download_verified_upload


class SelectedOperationsTests(unittest.TestCase):
    def test_unapproved_asset_source_is_rejected_before_network(self):
        with self.assertRaises(ValueError), patch.object(installer.requests, 'get') as get:
            installer.install({'enabled': True, 'asset': {'url': 'https://other.invalid/model.zip'}})
        get.assert_not_called()

    def test_disabled_selection_does_not_download_or_install(self):
        with patch.object(installer.requests, 'get') as get, patch.object(installer.subprocess, 'run') as run:
            installer.install({'enabled': False})
        get.assert_not_called(); run.assert_not_called()

    def test_corrupt_release_is_rejected(self):
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [b'corrupt']
        with patch.object(installer.requests, 'get', return_value=response), self.assertRaises(ValueError):
            installer.install({'enabled': True, 'asset': {'url': installer.PREFIX+'tag/file.zip', 'sha256': '0'*64}})

    def test_missing_result_never_claims_success(self):
        text = summary({'status': 'error', 'message': 'missing radar'})
        self.assertIn('계산 실패', text)
        self.assertIn('missing radar', text)
        self.assertNotIn('계산 완료', text)

    def test_status_includes_actual_model_and_origin(self):
        text = summary({'status': 'success', 'prediction_time': '2026-12-01T15:00:00+09:00',
                        'rain_model_selection_version': 'test-model-v1', 'forecasts': {'9001': {}},
                        'calculated_at': '2026-12-01T15:03:00+09:00'})
        self.assertIn('계산 완료', text)
        self.assertIn('test-model-v1', text)
        self.assertIn('15:00:00', text)

    def test_observation_phase_success_is_not_prediction_success(self):
        text = summary({'status': 'success', 'observation_database': {'status': 'saved'}})
        self.assertIn('계산 실패', text)
        self.assertNotIn('계산 완료', text)

    def test_new_artifact_404_is_retried_then_returns_identical_bytes(self):
        store = Mock(); store.api.side_effect = [RuntimeError('GitHub storage HTTP 404'), b'exact-uploaded-bytes']
        sleep = Mock()
        self.assertEqual(download_verified_upload(store, 42, sleep), b'exact-uploaded-bytes')
        sleep.assert_called_once_with(1)
        self.assertEqual(store.api.call_count, 2)

    def test_artifact_retry_stops_at_limit(self):
        store = Mock(); store.api.side_effect = RuntimeError('GitHub storage HTTP 404')
        sleep = Mock()
        with self.assertRaises(RuntimeError): download_verified_upload(store, 42, sleep)
        self.assertEqual(store.api.call_count, 6)
        self.assertEqual(sleep.call_count, 5)

    def test_artifact_permissions_and_hash_errors_are_not_retried(self):
        for message in ('GitHub storage HTTP 403', 'Weather checkpoint hash mismatch'):
            store = Mock(); store.api.side_effect = RuntimeError(message); sleep = Mock()
            with self.assertRaises(RuntimeError): download_verified_upload(store, 42, sleep)
            sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
