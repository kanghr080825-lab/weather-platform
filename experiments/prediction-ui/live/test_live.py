# BEGIN: jeraldinekr-max live input and model regression checks
import datetime as dt
import unittest
import numpy as np
from collect_predict import ProviderError, echo_features, lightning_events, KST
from inference import project


class LiveInputs(unittest.TestCase):
    def test_native_missing_codes_not_zero_echo(self):
        values = np.array([-30000, -25000, -20000, -21000, 3500, 4500], dtype=np.int16)
        features = echo_features(values, np.arange(len(values)))
        self.assertEqual(features['max_dbz'], 45)
        self.assertEqual(features['numeric_fraction'], 2/6)
        self.assertEqual(features['fraction_ge35'], 1)
        self.assertEqual(features['nominal_km2_ge45'], .25)
        missing = echo_features(values, np.arange(4))
        self.assertTrue(np.isnan(missing['max_dbz']))
        self.assertTrue(np.isnan(missing['fraction_ge35']))

    def test_no_event_requires_complete_provider_response(self):
        start = dt.datetime(2025, 8, 13, tzinfo=KST)
        end = start+dt.timedelta(hours=6)
        self.assertEqual(lightning_events(b'#START7777\n#7777END', start, end), [])
        with self.assertRaises(ProviderError):
            lightning_events(b'API ERROR: permission required', start, end)

    def test_right_closed_event_window_and_duplicate_ids(self):
        start = dt.datetime(2025, 8, 13, tzinfo=KST)
        end = start+dt.timedelta(hours=6)
        raw = b'#START7777\n1 2025-08-13 00:00:00+09:00 0 WKB 127 37 0\n2 2025-08-13 06:00:00+09:00 0 WKB 127 37 0\n2 2025-08-13 06:00:00+09:00 0 WKB 127 37 0\n#7777END'
        events = lightning_events(raw, start, end)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][0], end)

    def test_projection_preserves_horizon_and_union_constraints(self):
        p = project(np.array([[.8, .7, .2, .3, .1, .15]]))[0]
        self.assertTrue(np.all(p[:3] <= p[3:]+1e-7))
        for offset in [0, 3]:
            self.assertLessEqual(max(p[offset:offset+2]), p[offset+2]+1e-7)
            self.assertLessEqual(p[offset+2], sum(p[offset:offset+2])+1e-7)


if __name__ == '__main__':
    unittest.main()
# END: jeraldinekr-max live input and model regression checks
