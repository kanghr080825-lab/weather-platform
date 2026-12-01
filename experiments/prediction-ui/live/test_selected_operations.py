import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

import install_selected_rain as installer
from prediction_status_summary import summary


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
                        'rain_model_selection_version': 'test-model-v1'})
        self.assertIn('test-model-v1', text)
        self.assertIn('15:00:00', text)


if __name__ == '__main__':
    unittest.main()
