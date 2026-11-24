# BEGIN: jeraldinekr-max online label and storage safety tests
import datetime as dt
import unittest
from unittest.mock import Mock, patch
import numpy as np
import pandas as pd
from sklearn.isotonic import isotonic_regression
from online_learning import complete_labels, train_candidates
from plan1_runtime import coherent
from drive_store import DriveStore, DriveConfigurationError, parse_credentials

KST = dt.timezone(dt.timedelta(hours=9))
TARGETS = [f'{m}m_{band}' for m in [30, 60] for band in ['0_30km', '30_50km', 'within50km']]


class OnlineSafety(unittest.TestCase):
    def test_daily_training_requires_explicit_action(self):
        from pipeline import retraining_due
        for action in ['predict', None, '']:
            self.assertFalse(retraining_due({'action': action}))
        self.assertTrue(retraining_due({'action': 'retrain'}))

    def test_password_and_client_config_are_not_drive_credentials(self):
        for raw in ['', 'test-only-password', '{}', '{"installed":{}}', '[]']:
            with self.assertRaises(DriveConfigurationError):
                parse_credentials(raw)

    def test_prediction_works_without_drive_and_never_claims_saved(self):
        import tempfile
        import pipeline
        result = {'status': 'success', 'forecasts': {'108': {}}}
        with tempfile.TemporaryDirectory() as out, patch.dict('os.environ', {'GOOGLE_DRIVE_CREDENTIALS_JSON': ''}), patch('pipeline.collector.run', return_value=result) as collect:
            answer = pipeline.execute({'action': 'predict'}, out=out)
        collect.assert_called_once()
        self.assertEqual(answer['storage'], 'not_saved')
        self.assertEqual(answer['training']['status'], 'scheduled_daily')

    def test_daily_training_stops_without_drive_auth(self):
        import pipeline
        with patch.dict('os.environ', {'GOOGLE_DRIVE_CREDENTIALS_JSON': ''}), patch('pipeline.collector.run') as collect:
            with self.assertRaises(DriveConfigurationError):
                pipeline.execute({'action': 'retrain'})
        collect.assert_not_called()

    def sample(self):
        return pd.DataFrame([{'STN': 108, 'time': pd.Timestamp('2025-08-13'), 'latitude': 37., 'longitude': 127.}])

    def surface(self):
        return pd.DataFrame({'STN': [108]*5, 'time': pd.date_range('2025-08-13 01:00', periods=5, freq='h'), 'RN': [1., 2., 0., 4., 0.]})

    def test_future_and_unsettled_truths_are_not_zero(self):
        empty = pd.DataFrame(columns=['time', 'longitude', 'latitude'])
        result = complete_labels(None, self.sample(), self.surface(), empty, dt.datetime(2025, 8, 13, 4, tzinfo=KST))
        self.assertTrue(pd.isna(result.loc[0, 'mm_4h']))
        self.assertEqual(result.loc[0, 'mm_2h'], 3.)
        settled = complete_labels(result, self.sample(), self.surface(), empty, dt.datetime(2025, 8, 13, 5, tzinfo=KST))
        self.assertEqual(settled.loc[0, 'mm_4h'], 7.)

    def test_gap_in_future_gauge_data_remains_missing(self):
        surface = self.surface().drop(index=2)
        empty = pd.DataFrame(columns=['time', 'longitude', 'latitude'])
        result = complete_labels(None, self.sample(), surface, empty, dt.datetime(2025, 8, 13, 5, tzinfo=KST))
        self.assertTrue(pd.isna(result.loc[0, 'mm_4h']))
        self.assertEqual(result.loc[0, 'mm_1h'], 1.)

    def test_source_event_times_define_right_closed_labels(self):
        events = pd.DataFrame({'time': ['2025-08-13T00:00:00+09:00', '2025-08-13T00:30:00+09:00', '2025-08-13T01:00:00+09:00'],
                               'longitude': [127., 127., 127.], 'latitude': [37., 37., 37.36]})
        result = complete_labels(None, self.sample(), self.surface(), events, dt.datetime(2025, 8, 13, 5, tzinfo=KST))
        self.assertEqual(result.loc[0, 'y6_30m_0_30km'], 1.)
        self.assertEqual(result.loc[0, 'y6_30m_30_50km'], 0.)
        self.assertEqual(result.loc[0, 'y6_60m_30_50km'], 1.)

    def test_new_labels_do_not_immediately_replace_models(self):
        report, candidate = train_candidates(None, None, {'target_order': TARGETS}, self.sample(), None, None, None)
        self.assertEqual(report['status'], 'waiting_for_labels')
        self.assertIsNone(candidate)

    def test_one_class_holdout_blocks_retraining_without_fit(self):
        rows = []
        for day in range(1, 5):
            for hour in range(24):
                for station in [108, 119, 133, 159]:
                    row = {'STN': station, 'time': pd.Timestamp(2026, 7, day, hour)}
                    row.update({f'mm_{h}h': 0. for h in [1, 2, 4]})
                    row.update({'y6_'+target: 0. for target in TARGETS}); rows.append(row)
        report, candidate = train_candidates(None, None, {'target_order': TARGETS}, pd.DataFrame(rows), None, None, None)
        self.assertEqual(report['status'], 'waiting_for_validation_classes')
        self.assertIsNone(candidate)

    def test_fast_projection_matches_reference(self):
        data = np.random.default_rng(23).normal(size=(1000, 3))
        expected = np.vstack([isotonic_regression(row) for row in data])
        np.testing.assert_allclose(coherent(data), expected, atol=1e-12)

    def test_retention_never_trashes_historical_or_unmanaged_files(self):
        store = object.__new__(DriveStore)
        store.config = {'raw_folder_id': 'raw-test', 'raw_retention_hours': 24}
        now = dt.datetime(2026, 11, 24, tzinfo=dt.timezone.utc)
        store.list = Mock(return_value=[
            {'id': 'managed-old', 'createdTime': '2026-11-22T00:00:00Z', 'appProperties': {'weather_pipeline': 'plan1', 'kind': 'raw24h'}},
            {'id': 'seed-old', 'createdTime': '2026-11-22T00:00:00Z', 'appProperties': {'weather_pipeline': 'plan1', 'kind': 'seed'}},
            {'id': 'unmanaged', 'createdTime': '2026-11-22T00:00:00Z'},
            {'id': 'fresh', 'createdTime': '2026-11-23T23:30:00Z', 'appProperties': {'weather_pipeline': 'plan1', 'kind': 'raw24h'}}])
        store._request = Mock()
        self.assertEqual(store.expire_raw(now), 1)
        self.assertEqual(store._request.call_args.args[1], 'drive/v3/files/managed-old')
        self.assertEqual(store._request.call_args.kwargs['json'], {'trashed': True})


if __name__ == '__main__':
    unittest.main()
# END: jeraldinekr-max online label and storage safety tests
