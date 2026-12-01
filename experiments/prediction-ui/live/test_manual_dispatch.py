import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import zipfile

import pipeline

spec = importlib.util.spec_from_file_location('selected_dispatch_bridge', Path(__file__).resolve().parents[1]/'serve.py')
bridge = importlib.util.module_from_spec(spec); spec.loader.exec_module(bridge)


class ManualDispatchTests(unittest.TestCase):
    def test_same_name_artifact_uses_time_not_api_order_or_id(self):
        items = [{'name': 'result', 'id': 99, 'expired': False, 'created_at': '2026-12-01T01:00:00Z'},
                 {'name': 'result', 'id': 1, 'expired': False, 'created_at': '2026-12-01T02:00:00Z'},
                 {'name': 'result', 'id': 100, 'expired': True, 'created_at': '2026-12-01T03:00:00Z'}]
        self.assertEqual(bridge.newest_artifact(items, lambda a: a['name']=='result')['id'], 1)

    def test_button_dispatches_compute_without_writing_repository(self):
        job = 'a'*32
        result = {'status': 'success', 'request_id': job, 'forecasts': {'9001': {}}}
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w') as z: z.writestr('result.json', json.dumps(result))
        run = {'path': '.github/workflows/weather-hourly-plan1.yml', 'display_title': 'Weather prediction '+job,
               'id': 12, 'status': 'completed', 'html_url': 'https://github.com/example/run'}
        assets = [{'name': 'weather-hourly-plan1-12', 'expired': False, 'id': 4, 'created_at': '2026-12-01T02:00:00Z'}]
        api = Mock(side_effect=[None, {'workflow_runs': [dict(run, display_title='Weather prediction wrong'), run]},
                                {'artifacts': assets}, raw.getvalue()])
        with tempfile.TemporaryDirectory() as root, patch.object(bridge, 'CACHE', Path(root)), patch.object(bridge, 'github_token', return_value='fixture'), patch.object(bridge, 'github', api):
            bridge.JOBS[job] = {'id': job, 'status': 'running'}
            bridge.execute(job)
            self.assertEqual(bridge.JOBS[job]['status'], 'success')
            self.assertTrue((Path(root)/'latest-result.json').is_file())
        first = api.call_args_list[0]
        self.assertEqual(first.args[0], 'actions/workflows/weather-hourly-plan1.yml/dispatches')
        self.assertEqual(first.kwargs['method'], 'POST')
        self.assertEqual(first.args[2]['inputs']['request_id'], job)
        self.assertFalse(any(c.args[0].startswith('contents/') for c in api.call_args_list))

    def test_pipeline_keeps_manual_identity_from_dispatch(self):
        job = 'b'*32
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
            'WEATHER_REQUEST_ID': job, 'WEATHER_REQUESTED_AT': '2026-12-01T02:00:00+00:00',
            'WEATHER_OUTPUT_ROOT': root, 'WEATHER_ACTION': 'predict'}), patch.object(pipeline, 'execute', return_value={'status': 'success'}) as execute:
            pipeline.main()
        self.assertEqual(execute.call_args.args[0]['id'], job)
        self.assertEqual(execute.call_args.args[0]['trigger'], 'manual')

    def test_invalid_dispatch_identity_is_rejected_before_collection(self):
        with patch.dict(os.environ, {'WEATHER_REQUEST_ID': '../invalid'}), patch.object(pipeline, 'execute') as execute:
            with self.assertRaises(ValueError): pipeline.main()
        execute.assert_not_called()

    def test_latest_queries_only_operating_branch_and_uses_latest_attempt(self):
        result = {'status': 'success', 'model_plan': 'plan1', 'target_registry_version': bridge.TARGET_REGISTRY_VERSION,
                  'rain_model_selection_version': 'selected-fixture', 'forecasts': {'9001': {}}}
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w') as z: z.writestr('result.json', json.dumps(result))
        assets = [{'name': 'weather-hourly-plan1-12', 'expired': False, 'id': 99, 'created_at': '2026-12-01T01:00:00Z'},
                  {'name': 'weather-hourly-plan1-12', 'expired': False, 'id': 1, 'created_at': '2026-12-01T02:00:00Z'}]
        api = Mock(side_effect=[{'workflow_runs': [{'id': 12, 'path': '.github/workflows/weather-hourly-plan1.yml'}]},
                                {'artifacts': assets}, raw.getvalue()])
        with tempfile.TemporaryDirectory() as root, patch.object(bridge, 'CACHE', Path(root)), patch.object(bridge, 'LATEST_CHECK', 0), patch.object(bridge, 'github_token', return_value='fixture'), patch.object(bridge, 'github', api):
            output = bridge.latest_result()
        self.assertEqual(output['rain_model_selection_version'], 'selected-fixture')
        self.assertIn('branch=main', api.call_args_list[0].args[0])
        self.assertEqual(api.call_args_list[2].args[0], 'actions/artifacts/1/zip')


if __name__ == '__main__': unittest.main()
