import json
from pathlib import Path
import re
import unittest
import joblib
import numpy as np
import pandas as pd
from airport_registry import AIRPORTS, BY_ID, ICAOS, VERSION, decorate, daily_rain_observation
from observation_features import build_features
from collect_predict import KST
import datetime as dt

HERE = Path(__file__).resolve().parent


class FixedAirports(unittest.TestCase):
    def test_daily_rain_uses_same_origin_observation_and_preserves_missing(self):
        frame = pd.DataFrame({'STN':[9001], 'time':[pd.Timestamp('2026-11-25 10:00')], 'RN_DAY':[12.3], 'surface_aux_available':[1.]})
        self.assertEqual(daily_rain_observation(frame, '9001', '2026-11-25T01:00:00+00:00'), 12.3)
        self.assertIsNone(daily_rain_observation(frame, '9001', '2026-11-25T11:00:00+09:00'))
        for invalid in [np.nan, np.inf, -9.]:
            frame['RN_DAY'] = invalid
            self.assertIsNone(daily_rain_observation(frame, '9001', '2026-11-25T10:00:00+09:00'))
        frame['RN_DAY'] = 0.
        self.assertEqual(daily_rain_observation(frame, '9001', '2026-11-25T10:00:00+09:00'), 0.)
        frame['surface_aux_available'] = 0.
        self.assertIsNone(daily_rain_observation(frame, '9001', '2026-11-25T10:00:00+09:00'))
        frame['surface_aux_available'] = 1.
        frame['time'] = pd.Timestamp('2026-11-25 00:00')
        frame['RN_DAY'] = 20.
        self.assertEqual(daily_rain_observation(frame, '9001', '2026-11-25T00:00:00+09:00'), 0.)

    def test_exact_user_locked_airport_list_and_frontend_catalog(self):
        expected = {'RKSI', 'RKSS', 'RKPK', 'RKPC', 'RKTN', 'RKTU', 'RKJB', 'RKNY', 'RKJJ', 'RKPU', 'RKJY', 'RKPS', 'RKTH', 'RKJK', 'RKNW', 'RKSM', 'RKSW', 'RKTP', 'RKTI', 'RKNN', 'RKTY'}
        self.assertEqual(ICAOS, expected); self.assertEqual(len(AIRPORTS), 21)
        html = (HERE.parent/'preview.html').read_text(encoding='utf-8')
        embedded = json.loads(re.search(r'const airportRegistry=(\[.*?\]);</script>',html).group(1))
        self.assertEqual(embedded, AIRPORTS)
        self.assertLess(html.index('aria-label="예측 조건"'), html.index('id="station-map"'))
        self.assertGreater(html.index('aria-label="예측 조건"'), html.index('<article class="station-map"'))

    def test_daily_sum_requires_complete_nonnegative_hourly_observations(self):
        airport = AIRPORTS[0]
        origin = dt.datetime(2026,11,25,3,tzinfo=KST)
        frame = pd.DataFrame({'STN':[int(airport['id'])]})
        surface = pd.DataFrame({'STN':[airport['surface_aux_station']]*3, 'time':pd.date_range('2026-11-25 01:00', periods=3, freq='h'), 'RN':[1.,2.,0.], 'RN_DAY':[np.nan]*3})
        built = build_features(frame,surface,{},origin)
        self.assertEqual(built.observed_day_rain_mm.iloc[0],3.)
        for missing in [surface.drop(index=0), surface.assign(RN=[np.nan,2.,0.]), surface.assign(RN=[-9.,2.,0.])]:
            self.assertTrue(pd.isna(build_features(frame,missing,{},origin).observed_day_rain_mm.iloc[0]))
        direct = surface.assign(RN_DAY=[np.nan,np.nan,8.5])
        self.assertEqual(build_features(frame,direct,{},origin).observed_day_rain_mm.iloc[0],8.5)

    def test_historical_case_uses_exact_airport_coordinates(self):
        result = json.loads((HERE.parent/'history/2025-07-17.json').read_text(encoding='utf-8'))
        self.assertEqual(result['target_registry_version'], VERSION)
        missing = set(result['unavailable_targets'])
        self.assertEqual(len(missing), 6); self.assertFalse(missing & set(result['forecasts']))
        self.assertEqual(set(result['forecasts']) | missing, set(BY_ID))
        for key, row in result['forecasts'].items():
            self.assertEqual(row['airport_icao'], BY_ID[key]['icao'])
            self.assertEqual(row['latitude'], BY_ID[key]['latitude'])
            self.assertEqual(row['longitude'], BY_ID[key]['longitude'])
            self.assertEqual(row['surface_input_kind'], 'nearby_asos_auxiliary_not_airport_observation')
        with self.assertRaises(ValueError): decorate({'forecasts': {'108': {}}})
        with self.assertRaises(ValueError): decorate({'forecasts': {k: {} for k in result['forecasts']}})

    def test_complete_airport_rings_and_internal_ids_are_not_model_features(self):
        rings = np.load(HERE/'rings.npz')
        self.assertEqual(set(rings.files), {f"{a['id']}_{r}" for a in AIRPORTS for r in [10,30,50]})
        for key in rings.files:
            self.assertGreater(len(rings[key]), 0); self.assertTrue((rings[key] >= 0).all()); self.assertTrue((rings[key] < 2305*2881).all())
        for name in ['rain-observations.joblib','model.joblib','horizon-extension.joblib']:
            self.assertNotIn('STN', joblib.load(HERE/name)['features'])

    def test_auxiliary_asos_is_joined_without_replacing_airport_coordinates(self):
        airport = AIRPORTS[0]; origin = dt.datetime(2026,11,25,10,tzinfo=KST)
        frame = pd.DataFrame({'STN':[int(airport['id'])], 'latitude':[airport['latitude']], 'longitude':[airport['longitude']]})
        surface = pd.DataFrame({'STN':[airport['surface_aux_station']], 'time':[pd.Timestamp('2026-11-25 10:00')], 'TA':[7.], 'RN':[0.]})
        built = build_features(frame,surface,{},origin)
        self.assertEqual(built.TA.iloc[0],7.);self.assertEqual(built.latitude.iloc[0],airport['latitude'])
        missing = build_features(frame,surface.iloc[:0],{},origin)
        self.assertTrue(pd.isna(missing.TA.iloc[0]));self.assertEqual(missing.surface_aux_available.iloc[0],0.)

if __name__=='__main__': unittest.main()
