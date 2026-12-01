"""인터넷 실시간 기상(core/live_weather.py)·지도 지점 API 테스트. 실제 인터넷은 부르지 않는다."""
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core import live_weather as L
from core.models import Branch, Station

METAR_ROW = {"icaoId": "RKTU", "obsTime": 1796097600, "temp": 16, "dewp": 2, "wdir": 300, "wspd": 6, "visib": "6+",
             "altim": 1027.4, "clouds": [{"cover": "BKN", "base": 3000}], "wxString": "", "cover": "BKN",
             "rawOb": "METAR RKTU 010400Z 30006KT 9999 BKN030 16/02 Q1027", "fltCat": "VFR"}
OPEN_METEO = {
    "current": {"time": "2026-12-01T13:30", "temperature_2m": 13.3, "dew_point_2m": 2.5, "relative_humidity_2m": 48,
                "wind_speed_10m": 6.7, "wind_direction_10m": 300, "wind_gusts_10m": 15, "weather_code": 1,
                "pressure_msl": 1027.8, "visibility": 37080},
    "hourly": {"time": ["2026-12-01T09:00", "2026-12-01T15:00"], "weather_code": [3, 61]},
    "daily": {"time": ["2026-12-01", "2026-12-02", "2026-12-03"], "weather_code": [3, 2, 63],
              "temperature_2m_max": [13.3, 15.5, 12.7], "temperature_2m_min": [2.4, -0.2, 2.9],
              "precipitation_probability_max": [0, 14, 80]},
}


class LiveDecodeTests(SimpleTestCase):
    def test_visibility_and_wind(self):
        self.assertEqual(L._vis_m("6+"), 10000)
        self.assertEqual(L._vis_m(5.59), 9000)
        self.assertIsNone(L._vis_m(None))
        self.assertEqual(L._wind(300, 6), "300° 6kt")
        self.assertEqual(L._wind("VRB", 3, 12), "가변 3kt G12")
        self.assertEqual(L._wind(0, 0), "고요")

    def test_metar_is_used_only_for_its_own_airfield(self):
        with mock.patch.object(L, "_get", return_value=[METAR_ROW]):
            obs = L.metar_obs("RKTU", ["RKTU", "RKSM"])
            self.assertEqual(obs["kind"], "METAR")
            self.assertEqual((obs["temp"], obs["vis_m"], obs["cig_ft"], obs["qnh"]), (16, 10000, 3000, 1027))
            self.assertIsNone(L.metar_obs("RKTI", ["RKTU"]))   # 중원 METAR 없음 → 관측 없음

    def test_three_day_forecast_and_model_now(self):
        days = L.three_days(OPEN_METEO)
        self.assertEqual([d["name"] for d in days], ["오늘", "내일", "모레"])
        self.assertEqual(days[0]["am"][0], "흐림")
        self.assertEqual(days[0]["pm"][0], "비")
        self.assertEqual(days[2]["pop"], 80)
        now = L.model_now(OPEN_METEO)
        self.assertEqual((now["kind"], now["vis_m"], now["qnh"]), ("MODEL", 10000, 1028))

    def test_radar_tiles_cover_the_map(self):
        bbox = [124.0, 32.9, 131.2, 43.1]
        tiles = L._tiles_for(bbox, L.RADAR_ZOOM)
        boxes = [L._tile_bbox(x, y, L.RADAR_ZOOM) for x, y in tiles]
        self.assertLessEqual(min(b[0] for b in boxes), bbox[0])
        self.assertGreaterEqual(max(b[2] for b in boxes), bbox[2])
        self.assertLessEqual(min(b[1] for b in boxes), bbox[1])
        self.assertGreaterEqual(max(b[3] for b in boxes), bbox[3])


class MapStationApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("map", password="x")
        self.client.force_login(self.user)
        Station.objects.create(code="K-59", icao="RKTU", name="청주", branch=Branch.AF, lat=36.72, lon=127.5)
        Station.objects.create(code="GTS-47058", name="평양", branch=Branch.GTS, lat=39.03, lon=125.78, is_airbase=False)
        Station.objects.create(code="GMP", icao="RKSS", name="김포공항", branch=Branch.CIVIL, lat=37.56, lon=126.79)

    def test_map_shows_air_bases_and_north_korea_gts_only(self):
        data = self.client.get(reverse("core:api_map")).json()
        codes = {s["code"]: s for s in data["stations"]}
        self.assertEqual(set(codes), {"K-59", "GTS-47058"})
        self.assertTrue(codes["GTS-47058"]["gts"])

    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False})
    def test_live_api_respects_switch_and_unknown_code(self):
        r = self.client.get(reverse("core:api_live"), {"code": "K-59"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("인터넷 조회 꺼짐(LIVE_WEATHER=0)", r.json()["errors"])
        self.assertEqual(self.client.get(reverse("core:api_live"), {"code": "GMP"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("core:api_overlays")).json()["radar"], None)
