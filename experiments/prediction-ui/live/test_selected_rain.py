import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from selected_rain_runtime import (apply_predictions, normalize_tabular,
                                   prepare_inputs, radar_patch, verified_file)


class SelectedRainTests(unittest.TestCase):
    def setUp(self):
        self.frame = pd.DataFrame({'STN': [900001, 900002], 'RN': [.2, 0.],
                                   'surface_aux_available': [1., 1.]})
        self.result = {'forecasts': {str(s): {'probability_60m_within50km': .35,
                                            'rain_amount_mm_240m': 8.}
                                     for s in self.frame.STN}}
        self.predictions = {60: (np.array([.2, .3]), np.array([1., 2.])),
                            120: (np.array([.4, .5]), np.array([3., 4.])),
                            180: (np.array([.6, .7]), np.array([5., 6.]))}
        self.thresholds = {60: .3, 120: .45, 180: .65}

    def apply(self):
        return apply_predictions(self.result, self.frame, np.array([9., .1]),
                                 self.predictions, self.thresholds, 'fixture')

    def test_exact_heads_and_no_old_30m_amount_cap(self):
        output = self.apply()
        a = output['forecasts']['900001']
        self.assertEqual(a['rain_amount_mm_30m'], 9.)
        self.assertEqual(a['rain_amount_mm_180m'], 5.)
        self.assertEqual(a['rain_probability_180m'], .6)
        self.assertTrue(a['rain_occurrence_30m'])
        self.assertFalse(a['rain_occurrence_60m'])
        self.assertFalse(a['rain_occurrence_180m'])
        self.assertEqual(output['forecasts']['900002']['rain_occurrence_60m'], True)

    def test_preserves_lightning_four_hours_targets_and_input_result(self):
        before = copy.deepcopy(self.result)
        output = self.apply()
        self.assertEqual(self.result, before)
        self.assertEqual(set(output['forecasts']), set(before['forecasts']))
        for s in before['forecasts']:
            for key, value in before['forecasts'][s].items():
                self.assertEqual(output['forecasts'][s][key], value)

    def test_missing_observation_is_not_dry(self):
        self.frame.loc[0, 'RN'] = np.nan
        with self.assertRaises(ValueError):
            self.apply()

    def test_three_hours_must_not_be_interpolated(self):
        del self.predictions[180]
        with self.assertRaises(ValueError):
            self.apply()

    def test_bad_target_and_prediction_are_rejected_without_partial_update(self):
        self.predictions[120] = (np.array([1.2, .5]), np.array([3., 4.]))
        with self.assertRaises(ValueError):
            self.apply()
        self.assertNotIn('rain_amount_mm_30m', self.result['forecasts']['900001'])

    def test_frozen_normalization_and_missing_indicator(self):
        frame = pd.DataFrame({'a': [np.nan, 7.]})
        scaler = {'median': [3.], 'mean': [1.], 'sd': [2.]}
        np.testing.assert_array_equal(normalize_tabular(frame, ['a'], scaler), [[1., 1.], [3., 0.]])

    def test_native_quantization_preserves_valid_fraction(self):
        native = np.full((2881, 2305), -25000, dtype='int16')
        native[872:1128, 872:1128] = 3000
        patch = radar_patch(native, [1000, 1000])
        self.assertEqual(patch.shape, (2, 64, 64))
        self.assertTrue((patch[0] == round(40*255/80)).all())
        self.assertTrue((patch[1] == 255).all())

    def test_exact_radar_history_required(self):
        frame = self.frame.assign(time=pd.Timestamp('2025-08-13 12:00'))
        with self.assertRaisesRegex(ValueError, 'six-frame'):
            prepare_inputs(frame, {}, {'900001': [1000, 1000], '900002': [1000, 1000]},
                           {}, {}, pd.Timestamp('2025-08-13 12:00', tz='Asia/Seoul'))

    def test_checksum_and_package_path(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)/'weights.pt'
            p.write_bytes(b'fixture')
            spec = {'path': p.name, 'sha256': hashlib.sha256(b'fixture').hexdigest()}
            self.assertEqual(verified_file(temp, spec), p.resolve())
            p.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                verified_file(temp, spec)
            with self.assertRaises(ValueError):
                verified_file(temp, {'path': '../weights.pt', 'sha256': ''})


if __name__ == '__main__':
    unittest.main()
