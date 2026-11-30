from unittest.mock import patch
from django.test import SimpleTestCase, RequestFactory
from config import weather_db

class WeatherSnapshotTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().get('/weather-db/')
        self.request.user = type('User', (), {'is_authenticated': True})()

    @patch('config.weather_db._snapshot_rows')
    def test_observation_reads_canonical(self, rows):
        rows.return_value = [{'station': 'KMA-ASOS-108', 'source': 'ASOS'}]
        response = weather_db.observation_latest(self.request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(rows.call_args.args[0], 'observations')
        self.assertIn(b'KMA-ASOS-108', response.content)

    @patch('config.weather_db._snapshot_rows')
    def test_prediction_reads_canonical(self, rows):
        rows.return_value = [{'historical': 1, 'probability': 0.5}]
        response = weather_db.forecast_latest(self.request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(rows.call_args.args[0], 'predictions')
        self.assertIn(b'historical', response.content)

    @patch('config.weather_db._snapshot_rows', side_effect=RuntimeError)
    def test_unavailable_does_not_fall_back_to_demo(self, rows):
        self.assertEqual(weather_db.observation_latest(self.request).status_code, 503)
        self.assertEqual(weather_db.forecast_latest(self.request).status_code, 503)
