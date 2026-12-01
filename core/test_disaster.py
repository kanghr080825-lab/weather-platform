"""재난/안전 실황: 경계 단계 계산과 상황판 경보 띠."""
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core import demo_pages
from forecasts.models import WeatherWarning


def _warning(level, kind="강풍", area="강원영동"):
    return SimpleNamespace(level=level, kind=kind, area=area, issued_at=timezone.now(),
                           get_level_display=lambda: "경보" if level == "WARNING" else "주의보")


def _data(warnings=(), fire=30, pm10=20, mag=1.5, wave=1.0, bolt=0):
    regions = demo_pages.REGIONS
    level = "낮음" if fire <= 40 else "보통" if fire <= 60 else "높음" if fire <= 80 else "매우높음"
    grade = "좋음" if pm10 <= 30 else "보통" if pm10 <= 80 else "나쁨" if pm10 <= 150 else "매우나쁨"
    return {
        "warnings": list(warnings), "actions": [],
        "fire": [{"region": r, "index": fire, "level": level} for r in regions],
        "dust": [{"region": r, "pm10": pm10, "pm25": 10, "grade": grade} for r in regions],
        "quakes": [{"time": timezone.now() - timedelta(hours=3), "place": "시험 지점", "mag": mag, "intensity": "I"}],
        "sea": [{"area": "동해중부 앞바다", "wave": wave}],
        "lightning": [{"region": r, "count": bolt} for r in regions],
    }


class AssessTests(TestCase):
    def test_quiet_day_is_normal_with_no_banner_items(self):
        r = demo_pages.assess(_data())
        self.assertEqual(r["overall"]["label"], "정상")
        self.assertEqual(r["hot"], [])

    def test_levels_follow_thresholds(self):
        self.assertEqual(demo_pages.assess(_data(warnings=[_warning("ADVISORY")]))["overall"]["label"], "주의")
        self.assertEqual(demo_pages.assess(_data(warnings=[_warning("WARNING")]))["overall"]["label"], "경계")
        self.assertEqual(demo_pages.assess(_data(warnings=[_warning("WARNING")] * 3))["overall"]["label"], "심각")
        self.assertEqual(demo_pages.assess(_data(fire=90))["overall"]["label"], "경계")
        self.assertEqual(demo_pages.assess(_data(wave=3.4))["overall"]["label"], "주의")
        self.assertEqual(demo_pages.assess(_data(bolt=12))["overall"]["label"], "주의")
        self.assertEqual(demo_pages.assess(_data(mag=4.2))["overall"]["label"], "경계")

    def test_headline_names_the_worst_hazards_and_matrix_marks_region(self):
        r = demo_pages.assess(_data(warnings=[_warning("WARNING")], wave=3.4))
        self.assertTrue(r["headline"].startswith("강풍경보"))
        self.assertIn("파고 3.4m", r["headline"])
        row = next(m for m in r["matrix"] if m["region"] == "강원영동")
        self.assertEqual(row["cells"][0]["label"], "경계")
        self.assertEqual(r["action_items"][0]["label"], "주의")     # 파고 조치가 붙는다


class PageTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("forecaster-d", password="x"))

    def test_disaster_page_shows_status_frame(self):
        html = self.client.get(reverse("core:planned", args=("disaster-safety",))).content.decode()
        for part in ("ds-status", "ds-gauge", "ds-tiles", "ds-matrix", "상황 일지", "예시(합성)"):
            self.assertIn(part, html)

    def test_home_banner_appears_for_warning(self):
        WeatherWarning.objects.create(kind="강풍", level="WARNING", area="강원영동", issued_at=timezone.now())
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn('class="ds-mini"', html)
        self.assertIn('class="ds-mini-pop"', html)               # 아이콘에 올리면 펼쳐지는 내용
        self.assertIn("재난/안전 실황에서 보기 →", html)

    def test_home_banner_hidden_below_caution(self):
        with mock.patch.object(demo_pages, "disaster_brief", return_value=None):
            html = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn('class="ds-mini"', html)


class AirObsTests(TestCase):
    """항공기상관측: 공군 비행장만, 등록된 공군 비행장 전부."""
    def setUp(self):
        from core.models import Branch, Station
        self.client.force_login(User.objects.create_user("forecaster-a", password="x"))
        Station.objects.create(code="K-16", icao="RKSM", name="서울", branch=Branch.AF, lat=37.445, lon=127.114)
        Station.objects.create(code="K-18", icao="RKNN", name="강릉", branch=Branch.AF, lat=37.754, lon=128.944)
        Station.objects.create(code="GMP", icao="RKSS", name="김포공항", branch=Branch.CIVIL, lat=37.56, lon=126.79)

    def test_only_military_airfields(self):
        d = demo_pages.air_obs()
        self.assertEqual(sorted(r["icao"] for r in d["rows"]), ["RKNN", "RKSM"])
        self.assertEqual(d["airport_count"], 2)
        html = self.client.get(reverse("core:planned", args=("air-obs",))).content.decode()
        self.assertIn("RKSM", html)
        self.assertNotIn("RKSS", html)
        self.assertNotIn("김포", html)
