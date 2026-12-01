from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, RequestFactory, override_settings

from .weather_alerts import registry, summarize
from .lightning_views import home_alerts


class WeatherAlertsTests(SimpleTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 1, 10, 20, tzinfo=timezone.utc)
        self.data = {'status': 'success', 'prediction_time': '2026-12-01T10:00:00+00:00',
                     'target_registry_version': registry()['version'], 'forecasts': {}}
        for a in registry()['airports']:
            self.data['forecasts'][a['id']] = {'airport_icao': a['icao'], 'latitude': a['latitude'],
                'longitude': a['longitude'], 'rain_amount_mm_60m': 0., 'probability_60m_within50km': 0.}

    def test_boundaries_and_both_hazards(self):
        f = self.data['forecasts']['9001']; f.update(rain_amount_mm_60m=20., probability_60m_within50km=.3)
        r = summarize(self.data, self.now)
        self.assertEqual([(a['kind'], a['level']) for a in r['alerts']], [('rain','warning'),('lightning','caution')])
        self.assertEqual(r['missing'], 0)

    def test_caution_rain_warning_lightning(self):
        self.data['forecasts']['9001'].update(rain_amount_mm_60m=10., probability_60m_within50km=.5)
        r = summarize(self.data, self.now)
        self.assertEqual(r['alerts'][0]['kind'], 'lightning')
        self.assertEqual(r['alerts'][1]['level'], 'caution')

    def test_expired_and_future_results_never_raise_alerts(self):
        self.data['forecasts']['9001']['rain_amount_mm_60m'] = 100.
        for now in (self.now+timedelta(hours=1), self.now-timedelta(hours=1)):
            r = summarize(self.data, now)
            self.assertEqual(r['status'], 'stale'); self.assertFalse(r['alerts'])

    def test_missing_nan_and_invalid_probability_are_not_zero(self):
        f = self.data['forecasts']['9001']; f.update(rain_amount_mm_60m=float('nan'), probability_60m_within50km=1.5)
        r = summarize(self.data, self.now)
        self.assertEqual(r['status'], 'partial'); self.assertEqual(r['missing'], 2)

    def test_foreign_station_does_not_become_airport_alert(self):
        self.data['forecasts']['9001'].update(airport_icao='FAKE', rain_amount_mm_60m=100.)
        self.assertFalse(summarize(self.data,self.now)['alerts'])

    def test_failed_or_wrong_registry_results(self):
        for change in ({'status':'error'}, {'target_registry_version':'other'}, {'prediction_time':'bad'}):
            d=deepcopy(self.data);d.update(change)
            self.assertEqual(summarize(d,self.now)['status'],'unavailable')

    def test_no_alert_is_not_missing_and_refresh_failure_preserved(self):
        self.data['latest_refresh']={'status':'error'}
        r=summarize(self.data,self.now)
        self.assertEqual(r['status'],'ok');self.assertTrue(r['refresh_failed']);self.assertFalse(r['alerts'])

    def test_endpoint_failure_and_get_only(self):
        with patch('core.lightning_views.bridge',side_effect=RuntimeError('secret')):
            r=home_alerts(RequestFactory().get('/api/weather-alerts'))
            self.assertContains(r,'unavailable');self.assertNotContains(r,'secret')
        self.assertEqual(home_alerts(RequestFactory().post('/api/weather-alerts')).status_code,405)
