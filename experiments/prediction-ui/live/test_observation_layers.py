import datetime as dt
import unittest
import importlib.util
import io
import json
import pathlib
import tempfile
import zipfile
import pandas as pd
from map_observations import layer, layers, in_map

KST = dt.timezone(dt.timedelta(hours=9))


class ObservationWindows(unittest.TestCase):
    def setUp(self):
        self.origin = dt.datetime(2025, 7, 17, 13, tzinfo=KST)
        self.surface = pd.DataFrame({'STN': [254]*5, 'time': pd.date_range('2025-07-17 13:00', periods=5, freq='h'), 'RN': [99., 2., 3., 4., 5.]})
        self.coords = {254: {'longitude': 127.1286, 'latitude': 35.37131}}

    def test_full_peninsula_and_all_records_are_retained(self):
        self.assertTrue(in_map(130., 42.5))
        events = [(self.origin+dt.timedelta(minutes=10), 130., 42.5)]*1000
        data = layer(events, self.surface, self.coords, self.origin, minutes=30, future=True)
        self.assertEqual(len(data['lightning']), 1000)
        self.assertEqual(data['lightning_displayed'], data['lightning_total_in_view'])

    def test_past_and_future_windows_use_exact_boundaries(self):
        events = [(self.origin+dt.timedelta(minutes=m), 127., 36.) for m in [-30, 0, 30, 60, 240, 241]]
        future = layer(events, self.surface, self.coords, self.origin, minutes=30, future=True)
        self.assertEqual(len(future['lightning']), 1)
        self.assertEqual(future['lightning'][0]['time'], (self.origin+dt.timedelta(minutes=30)).isoformat())
        past = layers(events, self.surface, self.coords, self.origin)
        self.assertEqual(len(past['30']['lightning']), 1)
        self.assertEqual(past['30']['lightning'][0]['time'], self.origin.isoformat())
        four = layer(events, self.surface, self.coords, self.origin, minutes=240, future=True)
        self.assertEqual(len(four['lightning']), 3)

    def test_rain_accumulation_matches_selected_future_window(self):
        one = layer([], self.surface, self.coords, self.origin, minutes=60, future=True)
        four = layer([], self.surface, self.coords, self.origin, minutes=240, future=True)
        self.assertEqual(one['rain'][0]['amount_mm'], 2.)
        self.assertEqual(four['rain'][0]['amount_mm'], 14.)
        missing = layer([], self.surface.drop(index=2), self.coords, self.origin, minutes=240, future=True)
        self.assertEqual(missing['rain'], [])

    def test_hourly_rain_is_not_presented_as_measured_thirty_minutes(self):
        data = layer([], self.surface, self.coords, self.origin, minutes=30, future=True)
        self.assertEqual(data['rain'], [])
        self.assertEqual(data['rain_status'], 'minute_observations_unavailable')

    def test_latest_bridge_accepts_complete_observation_payload_over_one_megabyte(self):
        spec = importlib.util.spec_from_file_location('map_window_bridge_test', pathlib.Path(__file__).resolve().parents[1]/'serve.py')
        bridge = importlib.util.module_from_spec(spec); spec.loader.exec_module(bridge)
        result = {'status': 'success', 'model_plan': 'plan1', 'target_registry_version': 'airports-21-v1', 'forecasts': {}, 'observations': 'x'*(1024**2+100)}
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('result.json', json.dumps(result))
        def github(path, token, binary=False):
            if binary: return raw.getvalue()
            if path.startswith('actions/runs?'): return {'workflow_runs': [{'id': 1, 'path': '.github/workflows/weather-hourly-plan1.yml'}]}
            return {'artifacts': [{'id': 2, 'name': 'weather-hourly-plan1-1', 'expired': False}]}
        bridge.github = github; bridge.github_token = lambda: 'test-token'
        with tempfile.TemporaryDirectory() as directory:
            bridge.CACHE = pathlib.Path(directory)
            self.assertEqual(bridge.latest_result()['observations'], result['observations'])

if __name__ == '__main__': unittest.main()
