"""기상분석 › 데이터분석(지점별 통계) 테스트."""
from datetime import date, datetime, timezone as dt_tz

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.models import Role, Station, UserProfile
from observations.models import Observation

from . import analysis as an


def utc(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=dt_tz.utc)


class PeriodTests(SimpleTestCase):
    def test_modes(self):
        self.assertEqual(an.parse_period("day", {"date": "2026-11-16"})[:2], (date(2026, 11, 16),) * 2)
        s, e, desc = an.parse_period("month", {"month": "2026-02"})
        self.assertEqual((s, e, desc), (date(2026, 2, 1), date(2026, 2, 28), "2026년 2월"))
        self.assertEqual(an.parse_period("range", {"start": "2026-11-01", "end": "2026-11-07"})[:2],
                         (date(2026, 11, 1), date(2026, 11, 7)))

    def test_rejects_bad_input(self):
        for mode, params in [("day", {"date": "x"}), ("month", {"month": "2026-13"}), ("month", {}),
                             ("range", {"start": "2026-11-09", "end": "2026-11-01"}),
                             ("range", {"start": "2020-01-01", "end": "2026-11-01"}), ("year", {})]:
            with self.assertRaises(an.PeriodError, msg=f"{mode} {params}"):
                an.parse_period(mode, params)


class AnalysisTests(TestCase):
    def setUp(self):
        self.a = Station.objects.create(code="A", icao="RKAA", name="가지점", lat=37.0, lon=127.0, branch="AF")
        self.b = Station.objects.create(code="B", icao="RKBB", name="나지점", lat=35.0, lon=129.0, branch="CIVIL")
        self.k = Station.objects.create(code="K", icao="", name="기상청지점", lat=36.0, lon=128.0, branch="KMA")
        # KST 11/16 = UTC 11/15 15:00 ~ 11/16 14:59
        rows = [
            (self.a, utc(2026, 11, 15, 14, 59), dict(temperature_c=100.0)),  # 11/15 KST 23:59 → 일별(11/16)에서 제외
            (self.a, utc(2026, 11, 15, 15, 0), dict(temperature_c=10.0, wind_speed_kt=10.0, visibility_m=5000, precip_mm=1.0,
                                                    qnh_inhg=30.0)),
            (self.a, utc(2026, 11, 16, 3, 0), dict(temperature_c=20.0, wind_speed_kt=20.0, visibility_m=9000, precip_mm=2.5)),
            (self.a, utc(2026, 11, 16, 14, 59), dict(temperature_c=-5.0, qc_flag="fail")),  # QC 불량 제외
            (self.b, utc(2026, 11, 16, 0, 0), dict(temperature_c=7.0)),
            (self.k, utc(2026, 11, 16, 0, 0), dict(temperature_c=50.0)),
            (self.a, utc(2026, 12, 1, 0, 0), dict(temperature_c=1.0)),
        ]
        for st, t, kw in rows:
            Observation.objects.create(station=st, obs_time=t, source="AMOS", **kw)
        user = User.objects.create_user("an", password="Test-pass-123!")
        UserProfile.objects.create(user=user, role=Role.OPERATOR)
        self.client.force_login(user)

    def stats(self, element, stat, mode="day", **p):
        start, end, _ = an.parse_period(mode, p)
        rows, summary = an.station_stats(element, stat, start, end)
        return {r["code"]: r for r in rows}, summary

    def test_daily_uses_kst_boundaries_and_skips_qc_fail(self):
        rows, summary = self.stats("temp", "mean", date="2026-11-16")
        self.assertEqual(rows["A"]["value"], 15.0)  # (10+20)/2: 11/15 23:59 KST·QC fail 제외
        self.assertEqual(rows["A"]["count"], 2)
        self.assertEqual(rows["B"]["value"], 7.0)
        self.assertNotIn("K", rows)  # 기상청 지점은 기본(항공기상관측)에서 제외
        self.assertEqual(summary["max"]["name"], "가지점")
        self.assertEqual(summary["min"]["name"], "나지점")
        self.assertEqual((summary["stations"], summary["records"]), (2, 3))

    def test_statistics_and_units(self):
        self.assertEqual(self.stats("temp", "max", date="2026-11-16")[0]["A"]["value"], 20.0)
        self.assertEqual(self.stats("temp", "min", date="2026-11-16")[0]["A"]["value"], 10.0)
        self.assertEqual(self.stats("precip", "sum", date="2026-11-16")[0]["A"]["value"], 3.5)
        self.assertEqual(self.stats("temp", "count", date="2026-11-16")[0]["A"]["value"], 2)
        self.assertAlmostEqual(self.stats("wind_ms", "max", date="2026-11-16")[0]["A"]["value"], 10.2889, places=3)
        self.assertEqual(self.stats("vis", "mean", date="2026-11-16")[0]["A"]["value"], 7.0)  # m → km
        self.assertAlmostEqual(self.stats("qnh", "mean", date="2026-11-16")[0]["A"]["value"], 1015.917, places=2)

    def test_month_and_range_and_missing_data(self):
        rows, _ = self.stats("temp", "count", "month", month="2026-11")
        self.assertEqual(rows["A"]["count"], 3)  # 11월: 11/15 KST 23:59 의 1건 + 11/16 의 2건 (QC 불량·12월 자료 제외)
        rows, _ = self.stats("temp", "mean", "range", start="2026-12-01", end="2026-12-31")
        self.assertEqual(rows["A"]["value"], 1.0)
        self.assertIsNone(rows["B"]["value"])  # 자료 없는 지점은 value=None
        self.assertEqual(rows["B"]["count"], 0)

    def test_groups(self):
        start, end, _ = an.parse_period("day", {"date": "2026-11-16"})
        rows, _ = an.station_stats("temp", "mean", start, end, ["KMA"])
        self.assertEqual([r["code"] for r in rows], ["K"])

    def test_series_fills_empty_days(self):
        _, series = an.station_series("temp", "max", "A", date(2026, 11, 15), date(2026, 11, 18))
        self.assertEqual([(s["date"], s["value"]) for s in series],
                         [("2026-11-15", 100.0), ("2026-11-16", 20.0), ("2026-11-17", None), ("2026-11-18", None)])

    def test_api(self):
        r = self.client.get(reverse("climate:api_analysis"), {"element": "precip", "stat": "sum", "mode": "day",
                                                               "date": "2026-11-16", "group": ["AF", "CIVIL"]})
        data = r.json()
        self.assertEqual((r.status_code, data["label"], data["unit"], data["stat_label"]), (200, "강수량", "mm", "합계"))
        self.assertEqual({s["code"]: s["value"] for s in data["stations"]}, {"A": 3.5, "B": None})
        # 허용되지 않는 통계는 요소의 기본 통계로 대체
        r = self.client.get(reverse("climate:api_analysis"), {"element": "precip", "stat": "min", "mode": "day", "date": "2026-11-16"})
        self.assertEqual(r.json()["stat"], "sum")
        self.assertEqual(self.client.get(reverse("climate:api_analysis"), {"mode": "day", "date": "bad"}).status_code, 400)
        r = self.client.get(reverse("climate:api_analysis_series"), {"element": "temp", "stat": "max", "mode": "range",
                                                                      "start": "2026-11-15", "end": "2026-11-17", "station": "A"})
        self.assertEqual([s["value"] for s in r.json()["series"]], [100.0, 20.0, None])
        self.assertEqual(self.client.get(reverse("climate:api_analysis_series"), {"mode": "day", "date": "2026-11-16",
                                                                                   "station": "nope"}).status_code, 400)

    def test_page_renders_and_requires_login(self):
        r = self.client.get(reverse("climate:analysis"))
        self.assertContains(r, "데이터분석")
        self.assertContains(r, "js/mapzoom.js")  # 지도 확대·축소
        self.client.logout()
        self.assertEqual(self.client.get(reverse("climate:analysis")).status_code, 302)
