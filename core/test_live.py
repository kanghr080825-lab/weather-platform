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


@override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False})   # 지도 날씨도 인터넷을 부르지 않게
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

    def test_map_weather_falls_back_to_labelled_virtual_values(self):
        data = self.client.get(reverse("core:api_map"), {"hour": 6}).json()
        self.assertEqual(data["wx_source"], "가상 데이터(시연)")
        for s in data["stations"]:
            self.assertEqual(set(s["wx"]), {"temp", "icon", "sky", "rain_day", "wind_kt", "wind_dir", "vis_sm"})
            self.assertGreaterEqual(s["wx"]["rain_day"], 0)

    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": True})
    def test_map_weather_uses_open_meteo_and_survives_failure(self):
        with mock.patch.object(L, "_get", side_effect=OSError("offline")):
            self.assertEqual(self.client.get(reverse("core:api_map")).json()["wx_source"], "가상 데이터(시연)")

    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False, "DEMO_SEVERE": False})
    def test_live_api_respects_switch_and_unknown_code(self):
        r = self.client.get(reverse("core:api_live"), {"code": "K-59"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("인터넷 조회 꺼짐(LIVE_WEATHER=0)", r.json()["errors"])
        self.assertEqual(self.client.get(reverse("core:api_live"), {"code": "GMP"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("core:api_overlays")).json()["radar"], None)


class MapWeatherDecodeTests(SimpleTestCase):
    def test_picks_the_hour_and_day_and_uses_night_icons(self):
        from datetime import datetime
        rows = [{"hourly": {"time": ["2026-12-01T22:00", "2026-12-01T23:00"], "temperature_2m": [3.14, 2.96], "weather_code": [0, 1],
                            "wind_speed_10m": [5, 12.4], "wind_direction_10m": [300, 315], "visibility": [24000, 4828]},
                 "daily": {"time": ["2026-12-01", "2026-12-02"], "precipitation_sum": [12.34, 0.0]}},
                {"hourly": {"time": ["2026-12-01T23:00"], "temperature_2m": [-4.0], "weather_code": [63]},
                 "daily": {"time": ["2026-12-01"], "precipitation_sum": [None]}}]
        when = datetime(2026, 12, 1, 23, 10, tzinfo=L.KST)
        with mock.patch.object(L, "_get", return_value=rows):
            out = L.map_weather([("A", 37.0, 127.0), ("B", 39.0, 125.0)], when)
        self.assertEqual(out["A"], {"temp": 3.0, "icon": "mostly-night", "sky": "대체로 맑음", "rain_day": 12.3,
                                    "wind_kt": 12, "wind_dir": 315, "vis_sm": 3.0})
        self.assertEqual(out["B"]["rain_day"], None)
        self.assertEqual((out["B"]["wind_kt"], out["B"]["vis_sm"]), (None, None))
        self.assertEqual(L.vis_sm(24000), 10.0)


class DemoSevereTests(TestCase):
    """시연용 가상 집중호우: 강수 모드·레이더에만, '시연'으로 표시하고 끌 수 있다."""
    def setUp(self):
        cache.clear()
        self.client.force_login(User.objects.create_user("demo", password="x"))
        Station.objects.create(code="K-55", icao="RKSO", name="오산", branch=Branch.AF, lat=37.09, lon=127.03)
        Station.objects.create(code="GTS-47025", name="혜산", branch=Branch.GTS, lat=41.4, lon=128.17, is_airbase=False)

    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False, "DEMO_SEVERE": True})
    def test_heavy_rain_band_and_radar_are_labelled_demo(self):
        from core import demo_severe
        data = self.client.get(reverse("core:api_map")).json()
        self.assertEqual(data["demo_severe"], demo_severe.LABEL)
        rain = {s["name"]: s["rain_demo"] for s in data["stations"]}
        self.assertGreater(rain["오산"], 100)          # 강수대 한가운데는 집중호우
        self.assertLess(rain["혜산"], 1)               # 북쪽 멀리는 거의 없음
        ov = self.client.get(reverse("core:api_overlays")).json()
        self.assertTrue(ov["radar"]["demo"])
        png = self.client.get(reverse("core:demo_radar"))
        self.assertEqual((png.status_code, png["Content-Type"], png.content[:4]), (200, "image/png", b"\x89PNG"))

    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False, "DEMO_SEVERE": False})
    def test_switch_off(self):
        data = self.client.get(reverse("core:api_map")).json()
        self.assertEqual(data["demo_severe"], "")
        self.assertIsNone(data["stations"][0]["rain_demo"])

    @override_settings(PLATFORM={**settings.PLATFORM, "LIVE_WEATHER": False})
    def test_card_is_filled_with_five_day_demo_when_offline(self):
        d = self.client.get(reverse("core:api_live"), {"code": "K-55"}).json()
        self.assertTrue(d["demo"])
        self.assertEqual(len(d["days"]), 5)
        self.assertEqual([x["name"] for x in d["days"]][:3], ["오늘", "내일", "모레"])
        for day in d["days"]:
            self.assertIsNotNone(day["am_pop"]); self.assertIsNotNone(day["pm_pop"])
        for k in ("temp", "dew", "hum", "wind", "vis_m", "qnh"):
            self.assertIsNotNone(d["model"][k], k)


class FiveDayDecodeTests(SimpleTestCase):
    def test_am_pm_rain_chance_and_ceiling_estimate(self):
        om = {"daily": {"time": ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"],
                        "weather_code": [3, 61, 2, 1, 0], "temperature_2m_max": [9, 8, 10, 11, 12],
                        "temperature_2m_min": [1, 2, 0, -1, -2], "precipitation_probability_max": [20, 90, 10, 5, 0]},
              "hourly": {"time": ["2026-12-02T08:00", "2026-12-02T14:00"], "weather_code": [3, 63],
                         "precipitation_probability": [40, 90]}}
        days = L.three_days(om)
        self.assertEqual(len(days), 5)
        self.assertEqual(days[3]["name"], "금요일")
        self.assertEqual((days[1]["am_pop"], days[1]["pm_pop"]), (40, 90))
        self.assertEqual(days[0]["am_pop"], 20)       # 시간별 값이 없으면 일 최댓값
        self.assertEqual(L.ceiling_estimate(10, 7, 80), 1200)
        self.assertIsNone(L.ceiling_estimate(10, 7, 20))
