"""기상통계 테스트: 합성 자료 규칙, 집계 계산, 화면·CSV·입력 방어."""
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Branch, Classification, Role, Station, UserProfile

from . import airbase, stats
from .models import DailyClimate
from .synthetic import daily_records

PAGES = ["climate:conditional", "climate:temperature", "climate:precipitation", "climate:multi", "climate:airbase"]


def make_station(code, icao, name, branch=Branch.KMA, lat=37.5, lon=127.0, elev=50):
    return Station.objects.create(code=code, icao=icao, name=name, branch=branch, lat=lat, lon=lon,
                                  elevation_m=elev, is_airbase=False)


def add_day(station, d, **values):
    DailyClimate.objects.create(station=station, date=d, **values)


class SyntheticDataTests(TestCase):
    def test_records_are_deterministic_and_consistent(self):
        st = make_station("KMA-108", "", "서울(기상청)", lat=37.571, elev=86)
        first = list(daily_records(st, date(2024, 1, 1), date(2024, 12, 31)))
        again = list(daily_records(st, date(2024, 1, 1), date(2024, 12, 31)))
        self.assertEqual(len(first), 366)
        self.assertEqual(first, again)
        for r in first:
            self.assertLessEqual(r["ta_min"], r["ta_avg"])
            self.assertLessEqual(r["ta_avg"], r["ta_max"])
            self.assertGreaterEqual(r["rn_day"], 0)
            self.assertLessEqual(r["rn_max1h"], r["rn_day"])
            self.assertTrue(0 <= r["hm_avg"] <= 100)
            self.assertTrue(0 <= r["ss_hr"] <= 13.5)

    def test_seed_command_skips_gts_stations(self):
        make_station("K-59", "RKTU", "청주", branch=Branch.AF)
        make_station("GTS-1", "", "북한지점", branch=Branch.GTS)
        call_command("seed_climate", "--start", "2023", "--end", "2024", verbosity=0)
        self.assertEqual(DailyClimate.objects.count(), 365 + 366)
        self.assertFalse(DailyClimate.objects.filter(station__branch=Branch.GTS).exists())


class ClimateFixtureMixin:
    def setUp(self):
        self.seoul = make_station("KMA-108", "", "서울(기상청)")
        self.cheong = make_station("K-59", "RKTU", "청주", branch=Branch.AF)
        add_day(self.seoul, date(2020, 8, 1), ta_avg=28, ta_max=34, ta_min=24, dtr=10, rn_day=0, rn_max1h=0)
        add_day(self.seoul, date(2020, 8, 2), ta_avg=27, ta_max=33.5, ta_min=25.5, dtr=8, rn_day=2.0, rn_max1h=1.0)
        add_day(self.seoul, date(2021, 1, 10), ta_avg=-5, ta_max=0, ta_min=-12.5, dtr=12.5, rn_day=0.0, rn_max1h=0.0)
        add_day(self.seoul, date(2021, 8, 1), ta_avg=20, ta_max=30, ta_min=12, dtr=18, rn_day=95.0, rn_max1h=40.0)
        add_day(self.cheong, date(2020, 8, 1), ta_avg=26, ta_max=31, ta_min=21, dtr=10, rn_day=5, rn_max1h=2)


class ClimateStatsTests(ClimateFixtureMixin, TestCase):
    def cond(self, item, op, value):
        return [{"item": item, "op": op, "value": value}]

    def test_threshold_counts_days(self):
        r = stats.conditional_search([self.seoul], date(2020, 1, 1), date(2021, 12, 31), 1, 12,
                                     self.cond("ta_max", "ge", 33), "AND")
        self.assertEqual((r["hit_days"], r["total_days"]), (2, 4))
        self.assertEqual(r["year_counts"], {2020: 2})

    def test_and_or_join(self):
        conds = self.cond("ta_max", "ge", 33) + [{"item": "rn_day", "op": "ge", "value": 80}]
        args = (date(2020, 1, 1), date(2021, 12, 31), 1, 12, conds)
        self.assertEqual(stats.conditional_search([self.seoul], *args, "AND")["hit_days"], 0)
        self.assertEqual(stats.conditional_search([self.seoul], *args, "OR")["hit_days"], 3)

    def test_month_range_wraps_over_year_end(self):
        r = stats.conditional_search([self.seoul], date(2020, 1, 1), date(2021, 12, 31), 7, 2, [], "AND")
        self.assertEqual(r["total_days"], 4)  # 7~2월: 8월과 1월 자료가 모두 포함
        r = stats.conditional_search([self.seoul], date(2020, 1, 1), date(2021, 12, 31), 3, 5, [], "AND")
        self.assertEqual(r["total_days"], 0)

    def test_temperature_extremes_and_histogram(self):
        rep = stats.temperature_report(self.seoul, "year", date(2020, 1, 1), date(2021, 12, 31))
        self.assertEqual([r["label"] for r in rep["rows"]], ["2020", "2021"])
        self.assertEqual((rep["hi"]["date"], rep["hi"]["ta_max"]), (date(2020, 8, 1), 34))
        self.assertEqual(rep["lo"]["ta_min"], -12.5)
        hist = dict(rep["hist"])
        self.assertEqual(hist["25℃ 이상"], 2)
        self.assertEqual(hist["-5~0℃"], 1)

    def test_precipitation_summary_and_climatology(self):
        rep = stats.precipitation_report(self.seoul, "month", date(2020, 1, 1), date(2021, 12, 31))
        self.assertEqual(rep["summary"]["total"], 97.0)
        self.assertEqual(rep["summary"]["days"], 2)  # 0.1mm 이상인 날만
        self.assertEqual(rep["top"][0]["date"], date(2021, 8, 1))
        self.assertEqual(rep["hr"]["rn_max1h"], 40.0)
        self.assertEqual(rep["climatology"][7], 48.5)  # 8월: 2020년 2.0mm, 2021년 95.0mm 의 평균

    def test_multi_station_summary(self):
        rep = stats.multi_report([self.seoul, self.cheong], 2020, 2021, date(2020, 1, 1), date(2021, 12, 31), "rn_day")
        seoul_cells = rep["rows"][0][1]
        cheong_cells = rep["rows"][1][1]
        self.assertEqual(seoul_cells[5], 48.5)  # 연평균 강수량: 97mm ÷ 2년
        self.assertEqual(cheong_cells[5], 2.5)
        self.assertEqual(rep["diff"][5], 46.0)
        self.assertEqual(rep["series"][0][2], [2.0, 95.0])
        self.assertEqual(rep["series"][1][2], [5.0, None])

    def test_day_range_is_capped(self):
        first, last = date(2020, 1, 1), date(2021, 12, 31)
        sd, ed, note = stats.day_range({"sd": "2020-01-01", "ed": "2021-12-31"}, first, last)
        self.assertEqual((ed - sd).days + 1, stats.MAX_DAYS)
        self.assertIn("366일", note)


class ClimateViewTests(ClimateFixtureMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user("forecaster", password="Test-pass-123!")
        UserProfile.objects.create(user=self.user, role=Role.FORECASTER, clearance=Classification.RESTRICTED)
        self.client.force_login(self.user)

    @override_settings(DEMO_AUTO_LOGIN=False)
    def test_login_required(self):
        self.client.logout()
        for name in PAGES:
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)

    def test_pages_render_with_defaults(self):
        for name in PAGES:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_pages_render_without_data(self):
        DailyClimate.objects.all().delete()
        for name in PAGES:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_menu_has_climate_group(self):
        r = self.client.get(reverse("climate:conditional"))
        groups = {g["title"]: [link["label"] for link in g["links"]] for g in r.context["MENU"]}
        self.assertEqual(groups["기상통계"], ["조건별통계", "기온분석", "강수량 분석", "다중지점 통계", "기후 분석"])

    def test_conditional_result_and_csv(self):
        params = {"stations": "KMA-108", "item1": "ta_max", "op1": "ge", "val1": "33"}
        r = self.client.get(reverse("climate:conditional"), params)
        self.assertContains(r, "조건 만족 일수")
        r = self.client.get(reverse("climate:conditional"), {**params, "format": "csv"})
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        lines = r.content.decode("utf-8-sig").strip().splitlines()
        self.assertEqual(len(lines), 3)  # 머리글 + 해당일 2건
        self.assertIn("2020-08-01", lines[1])

    def test_multi_needs_two_stations(self):
        r = self.client.get(reverse("climate:multi"), {"stations": "KMA-108"})
        self.assertContains(r, "2곳 이상")

    def test_multi_table_and_csv(self):
        params = {"stations": ["KMA-108", "K-59"], "element": "rn_day", "sy": "2020", "ey": "2021"}
        r = self.client.get(reverse("climate:multi"), params)
        self.assertContains(r, "최대-최소 차")
        r = self.client.get(reverse("climate:multi"), {**params, "format": "csv"})
        self.assertIn("서울(기상청)", r.content.decode("utf-8-sig"))

    def test_temperature_daily_csv(self):
        r = self.client.get(reverse("climate:temperature"),
                            {"station": "KMA-108", "unit": "day", "sd": "2020-08-01", "ed": "2020-08-02", "format": "csv"})
        lines = r.content.decode("utf-8-sig").strip().splitlines()
        self.assertEqual(lines[0], "일시,평균기온(℃),최고기온(℃),최저기온(℃),일교차(℃)")
        self.assertEqual(len(lines), 3)

    def test_precipitation_page_shows_heavy_day(self):
        r = self.client.get(reverse("climate:precipitation"), {"station": "KMA-108", "unit": "year",
                                                              "sy": "2020", "ey": "2021"})
        self.assertContains(r, "2021-08-01")

    def test_bad_parameters_do_not_crash(self):
        junk = {"sy": "abc", "ey": "9999", "unit": "zzz", "mf": "99", "mt": "-3", "sd": "2030-13-40", "ed": "x",
                "item1": "__proto__", "op1": "drop", "val1": "nan", "stations": ["NOPE", "KMA-108"],
                "element": "?", "station": "??"}
        for name in PAGES:
            self.assertEqual(self.client.get(reverse(name), junk).status_code, 200, name)
            self.assertEqual(self.client.get(reverse(name), {**junk, "format": "csv"}).status_code, 200, name)


class AirbaseClimateTests(TestCase):
    """기후 분석: 집계 JSON 만으로 동작하고 외부 서버(iframe)에 의존하지 않는다."""

    def setUp(self):
        self.client.force_login(User.objects.create_user("ab"))
        self.url = reverse("climate:airbase")

    def test_data_is_complete(self):
        data = airbase.load()
        self.assertEqual(len(data["bases"]), 12)
        for b in data["bases"]:
            self.assertEqual(len(b["years"]), b["n_years"], b["id"])
            for row in b["colours"]:
                self.assertAlmostEqual(sum(row), 100, delta=0.1)
            for rose in b["rose"].values():
                self.assertAlmostEqual(sum(map(sum, rose["freq"])), 100, delta=0.5)
            for k, rows in b["month_hour"].items():
                self.assertEqual([len(r) for r in rows], [24] * 12, k)

    def test_every_base_and_option_renders(self):
        data = airbase.load()
        for b in data["bases"]:
            r = self.client.get(self.url, {"base": b["id"]})
            self.assertContains(r, f"<h3>{b['name']} ({b['unit']})</h3>")
        for key in ["flyable", *data["hazards"]]:
            self.assertEqual(self.client.get(self.url, {"ind": key}).context["ind"], key)
        for key in [*airbase.METRICS, *data["hazards"]]:
            self.assertEqual(self.client.get(self.url, {"metric": key}).context["metric"], key)
        for key in data["seasons"]:
            self.assertEqual(self.client.get(self.url, {"season": key}).context["season"], key)

    def test_native_page_without_external_server(self):
        r = self.client.get(self.url)
        self.assertNotContains(r, "<iframe")
        self.assertNotContains(r, "onrender.com")
        self.assertContains(r, "예시(합성) 자료")
        for kind in ("grid", "multi", "stacked", "rose"):
            self.assertContains(r, f'data-rchart="{kind}"')

    def test_base_links_keep_options(self):
        r = self.client.get(self.url, {"base": "suwon", "ind": "hz_ts", "hz": ["hz_heat"], "season": "여름"})
        for row in r.context["rows"]:
            self.assertIn("ind=hz_ts&hz=hz_heat&", row["url"])

    def test_old_address_redirects(self):
        self.assertRedirects(self.client.get(reverse("operations:opwx_climate")), self.url)

    def test_missing_data_file(self):
        with mock.patch.object(airbase, "load", return_value=None):
            self.assertContains(self.client.get(self.url), "집계 자료가 없습니다")
