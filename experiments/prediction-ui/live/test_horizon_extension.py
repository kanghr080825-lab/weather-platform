import copy
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from train_lightning_horizons import labels
from train_rain30 import parse, rain_label
from horizon_extension import apply_extension


class ConstantClassifier:
    def __init__(self, p): self.p = p
    def predict_proba(self, x): return np.tile([1-self.p, self.p], (len(x), 1))


class AddedHorizons(unittest.TestCase):
    def test_lightning_requires_every_exact_hour(self):
        data = pd.DataFrame({'STN': [108]*4, 'time': pd.to_datetime(['2025-06-05 00:00', '2025-06-05 01:00', '2025-06-05 03:00', '2025-06-05 04:00']),
                             'y6_60m_within50km': [0., 1., 0., 0.]})
        y = labels(data, 2, 'within50km')
        self.assertEqual(y[0], 1.)
        self.assertTrue(np.isnan(y[1]))
        self.assertEqual(y[2], 0.)
        self.assertTrue(np.isnan(y[3]))

    def test_rain_uses_two_nonoverlapping_observed_totals(self):
        origin = pd.Timestamp('2025-08-13 00:00')
        data = pd.DataFrame({'time': pd.date_range(origin, periods=31, freq='min'), 'RN-15m': np.ones(31)})
        data.loc[15, 'RN-15m'] = 1.2; data.loc[30, 'RN-15m'] = 2.3
        self.assertAlmostEqual(rain_label(data, origin), 3.5)
        self.assertTrue(np.isnan(rain_label(data.drop(index=8), origin)))
        data.loc[5, 'RN-15m'] = -99
        self.assertTrue(np.isnan(rain_label(data, origin)))

    def test_incomplete_provider_response_is_not_dry(self):
        with self.assertRaises(ValueError): parse(b'#START7777\n')

    def test_extension_preserves_existing_heads_and_spatial_time_bounds(self):
        bands = ['0_30km', '30_50km', 'within50km']
        original = {f'probability_{m}m_{b}': .15 for m in [30, 60] for b in bands}
        original.update(rain_probability_60m=.2, rain_amount_mm_60m=1.)
        heads = {f'{m}m_{b}': {'model': ConstantClassifier(.8), 'calibrator': ConstantClassifier(p), 'threshold': .4}
                 for m in [120, 240] for b, p in zip(bands, [.01, .02, .9])}
        bundle = {'features': ['x'], 'heads': heads, 'version': 'test'}
        result = {'forecasts': {'108': copy.deepcopy(original)}}
        with patch('horizon_extension.bundle', return_value=bundle):
            result = apply_extension(result, pd.DataFrame({'STN': [108], 'x': [0.]}))
        f = result['forecasts']['108']
        for key, value in original.items(): self.assertEqual(f[key], value)
        for m in [120, 240]:
            a, b, union = [f[f'probability_{m}m_{band}'] for band in bands]
            self.assertGreaterEqual(union, max(a, b)); self.assertLessEqual(union, a+b+1e-12)
            prior = 60 if m == 120 else 120
            old_intersection = f[f'probability_{prior}m_0_30km']+f[f'probability_{prior}m_30_50km']-f[f'probability_{prior}m_within50km']
            self.assertGreaterEqual(a+b-union+1e-12, old_intersection)
            for band in bands: self.assertGreaterEqual(f[f'probability_{m}m_{band}'], f[f'probability_{60 if m==120 else 120}m_{band}'])

if __name__ == '__main__': unittest.main()
