"""예보 › 기지예보(개황·일출월출·강수예보·중기 예보) 테스트."""
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Role, Station, UserProfile
from operations.astro import moon_info

from . import base_forecast as bf
from .management.commands.extend_forecasts import cycle_issue
from .models import Forecast, ForecastKind, ForecastPoint


class AstroMoonTests(SimpleTestCase):
    def test_first_quarter_moon_matches_almanac(self):
        # 2026-11-17 청주: 상현 무렵 — 낮 1시쯤 뜨고 자정 무렵 진다(현행 화면 13:06 / 00:02)
        m = moon_info(date(2026, 11, 17), 36.717, 127.499)
        self.assertEqual((m["rise"].hour, m["rise"].date()), (13, date(2026, 11, 17)))
        self.assertLessEqual(abs(m["rise"].minute - 6), 6)
        self.assertEqual(m["set"].date(), date(2026, 11, 18))  # 월몰은 다음날 새벽
        self.assertEqual(m["set"].hour, 0)
        self.assertTrue(45 <= m["illum"] <= 56)
        self.assertTrue(m["waxing"])

    def test_new_and_full_moon(self):
        self.assertLessEqual(moon_info(date(2026, 11, 9), 36.7, 127.5)["illum"], 3)
        full = moon_info(date(2026, 11, 24), 36.7, 127.5)
        self.assertGreaterEqual(full["illum"], 97)

    def test_moon_icon_path(self):
        self.assertEqual(bf.moon_path(0, True), ("", False))
        path, flip = bf.moon_path(100, True)
        self.assertTrue(path.startswith("M0 -10.0A") and not flip)
        self.assertTrue(bf.moon_path(30, False)[1])  # 기우는 달은 좌우 반전


class TextRuleTests(SimpleTestCase):
    def pt(self, hour, **kw):
        t = timezone.make_aware(timezone.datetime(2026, 11, 18, hour, 0))
        return ForecastPoint(valid_time=t, **kw)

    def test_class_runs_absorbs_short_runs_and_caps_count(self):
        self.assertEqual(bf.class_runs([0, 0, 0, 1, 0, 0, 0]), [(0, 7)])  # 1시간짜리는 흡수
        self.assertEqual(bf.class_runs([0, 0, 2, 2, 2, 0, 0]), [(0, 2), (2, 5), (5, 7)])
        runs = bf.class_runs([0, 0, 1, 1, 2, 2, 0, 0, 1, 1, 2, 2])
        self.assertLessEqual(len(runs), 4)
        self.assertEqual((runs[0][0], runs[-1][1]), (0, 12))

    def test_wind_phases(self):
        calm = [self.pt(h, wind_dir=270, wind_speed_kt=8, gust_kt=None) for h in range(0, 6)]
        w = bf.wind_summary(calm)
        self.assertEqual((w["text"], w["kts"], w["name"], w["rot"]), ("270 08/08", "08/08KTS", "서", 90))
        windy = calm + [self.pt(h, wind_dir=300, wind_speed_kt=20, gust_kt=30) for h in range(6, 12)]
        text = bf.wind_summary(windy)["text"]
        self.assertIn("→(6시)", text)
        self.assertIn("20/30", text)

    def test_visibility_text(self):
        pts = ([self.pt(h, visibility_m=10000, sky="SKC") for h in range(0, 4)]
               + [self.pt(h, visibility_m=2000, sky="BR/FG") for h in range(4, 8)]
               + [self.pt(h, visibility_m=10000, sky="SKC") for h in range(8, 12)])
        self.assertEqual(bf.vis_summary(pts), "10+ →(4시) 2FG →(8시) 10+")
        self.assertEqual(bf.vis_summary([]), "-")

    def test_precip_events_merge_and_bands(self):
        mm = {2: 0.5, 3: 1.5, 4: 4.0, 6: 2.0}  # 5시 한 시간만 비 없음(간격 2시간 이내 → 같은 강수)
        pts = [self.pt(h, precip_mm=mm.get(h, 0.0), pop=70) for h in range(0, 12)]
        ev = bf.precip_events(pts)
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["total"], ev[0]["peak"], ev[0]["hours"]), (8.0, 4.0, 4))
        self.assertIn("TRACE", ev[0]["detail"])
        self.assertIn("3~6mm/h", ev[0]["detail"])
        far = [self.pt(h, precip_mm=1.0 if h in (1, 9) else 0.0, pop=50) for h in range(0, 12)]
        self.assertEqual(len(bf.precip_events(far)), 2)  # 8시간 떨어지면 별개의 강수


class BaseForecastPageTests(TestCase):
    def setUp(self):
        self.af = Station.objects.create(code="K-59", icao="RKTU", name="청주", lat=36.717, lon=127.499, branch="AF",
                                         is_airbase=True)
        self.bare = Station.objects.create(code="K-1", icao="RKPK", name="김해", lat=35.17, lon=128.94, branch="AF",
                                           is_airbase=True)
        user = User.objects.create_user("fc", password="Test-pass-123!")
        UserProfile.objects.create(user=user, role=Role.FORECASTER, home_station=self.af)
        self.client.force_login(user)

    def make_points(self, station, days=7):
        issue = cycle_issue(timezone.now())
        ForecastPoint.objects.bulk_create([
            ForecastPoint(station=station, model="KIM", issue_time=issue, valid_time=issue + timedelta(hours=h),
                          wind_dir=270, wind_speed_kt=8, visibility_m=10000, ceiling_ft=25000, precip_mm=0.0,
                          temperature_c=5.0 + h % 5, pop=10, sky="SKC") for h in range(days * 24 + 1)])

    def test_summary_structure(self):
        self.make_points(self.af)
        d = bf.summarize(self.af)
        self.assertTrue(d["has_data"])
        self.assertEqual((len(d["days"]), len(d["outlook"])), (2, 5))
        self.assertEqual([x["rel"] for x in d["days"]], ["오늘", "내일"])
        self.assertTrue(all(o["hours"] > 0 for o in d["outlook"][:4]))
        self.assertEqual(d["events"], [])
        self.assertEqual(d["days"][0]["sunmoon"]["sunrise"].count(":"), 1)

    def test_page_uses_home_station_and_station_param(self):
        self.make_points(self.af)
        Forecast.objects.create(kind=ForecastKind.TAF, station=self.af, title="청주 TAF", issue_time=timezone.now(),
                                valid_from=timezone.now(), valid_to=timezone.now() + timedelta(hours=24),
                                text="TAF RKTU 270008KT 9999 SCT040")
        r = self.client.get(reverse("forecasts:taf"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["station"], self.af)  # 사용자의 소속 기지가 기본
        self.assertContains(r, "TAF RKTU 270008KT")
        self.assertContains(r, "중기 예보")
        self.assertContains(r, "js/mapzoom.js")  # 지도 확대·축소
        r = self.client.get(reverse("forecasts:taf"), {"station": "K-1"})
        self.assertEqual(r.context["station"], self.bare)
        self.assertContains(r, "예보 자료가 없습니다")
        self.assertEqual(self.client.get(reverse("forecasts:taf"), {"station": "nope"}).context["station"], self.af)

    def test_home_panel_fragment(self):
        self.make_points(self.af)
        kma = Station.objects.create(code="KMA-1", name="강릉(기상청)", lat=37.75, lon=128.89, branch="KMA", is_airbase=False)
        r = self.client.get(reverse("forecasts:taf_panel", args=["K-59"]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "bf-compact")
        self.assertContains(r, "청주")
        self.assertContains(r, "강수예보")
        self.assertContains(r, "?station=K-59")  # 전체 보기 링크
        self.assertNotContains(r, "<html")  # 조각만 내려보낸다
        r = self.client.get(reverse("forecasts:taf_panel", args=["K-1"]))
        self.assertContains(r, "예보 자료가 없습니다")
        r = self.client.get(reverse("forecasts:taf_panel", args=[kma.code]))
        self.assertContains(r, "기지예보 대상이 아닙니다")
        self.assertEqual(self.client.get(reverse("forecasts:taf_panel", args=["nope"])).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("forecasts:taf_panel", args=["K-59"])).status_code, 302)

    def test_home_page_wires_the_panel(self):
        r = self.client.get(reverse("core:home"))
        self.assertContains(r, 'id="bfPanel"')
        self.assertContains(r, 'id="ovLabels"')  # 지점 라벨 체크박스(기본 켜짐)
        self.assertContains(r, "/forecast/taf/panel/CODE/")

    def test_home_order_is_map_then_now_then_base_forecast(self):
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertTrue(html.index('class="home-left"') < html.index('class="now-panel"') < html.index('id="bfPanel"'))

    def test_home_daily_forecast_covers_five_days_but_hourly_stays_48h(self):
        self.make_points(self.af, days=7)
        d = self.client.get(reverse("core:api_station", args=["K-59"])).json()
        self.assertEqual(len(d["daily"]), 5)
        self.assertEqual([x["rel"] for x in d["daily"]][:3], ["오늘", "내일", "모레"])
        self.assertTrue(all(x["min"] is not None for x in d["daily"][:4]))
        self.assertLessEqual(len(d["hourly"]), 49)

    def test_no_stations(self):
        Station.objects.all().delete()
        self.assertContains(self.client.get(reverse("forecasts:taf")), "예보를 볼 수 있는 기지가 없습니다")

    def test_extend_forecasts_command_is_additive_and_idempotent(self):
        out = lambda *a: call_command("extend_forecasts", *a, stdout=__import__("io").StringIO())
        out("--days", "2")
        n = ForecastPoint.objects.count()
        self.assertEqual(n, 2 * (2 * 24 + 1))  # 기지 2곳 × 49시간
        out("--days", "2")  # 같은 회차는 건너뜀
        self.assertEqual(ForecastPoint.objects.count(), n)
        self.assertEqual(Forecast.objects.filter(kind=ForecastKind.TAF).count(), 2)
        out("--remove")
        self.assertEqual(ForecastPoint.objects.count(), 0)
