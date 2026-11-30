"""비행기지 작전기상 화면: iframe 없이 이 서버에서 스냅샷으로 그린다."""
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.models import Classification, Role, UserProfile

from . import airbase_overview as ab


class SnapshotTests(SimpleTestCase):
    def setUp(self):
        ab.snapshot.cache_clear()
        self.addCleanup(ab.snapshot.cache_clear)

    def test_twelve_bases_with_known_grades_inside_map(self):
        bases = ab.snapshot()["bases"]
        self.assertEqual(len(bases), 12)
        self.assertEqual(len({b["name"] for b in bases}), 12)
        W, S, E, N = ab.VIEW_BBOX
        for b in bases:
            self.assertIn(b["grade"], ab.GRADE_COLORS, b["name"])
            self.assertTrue(W <= b["lon"] <= E and S <= b["lat"] <= N, b["name"])

    def test_kpis_match_the_source_screen(self):
        values = [k["value"] for k in ab.context()["kpis"]]
        self.assertEqual(values, ["12 / 12", 0, 0, 0])

    def test_table_rows_are_formatted_like_the_source(self):
        rows = {r["name"]: r for r in ab.context()["rows"]}
        daegu = rows["대구"]
        self.assertEqual((daegu["grade"], daegu["wind"], daegu["ceiling"]), ("WHT", "031° 4.7 m/s", "1,969 ft"))
        self.assertEqual(rows["성남(서울공항)"]["ceiling"], "없음")

    def test_map_draws_one_marker_per_base(self):
        self.assertEqual(ab.context()["map"].count('class="ab-pt"'), 12)

    def test_missing_snapshot_reports_no_data(self):
        with mock.patch.object(ab, "DATA_FILE", Path("no-such-file.json")):
            ab.snapshot.cache_clear()
            ctx = ab.context()
        self.assertTrue(ctx["missing"])
        self.assertEqual(ctx["rows"], [])


class OverviewViewTests(TestCase):
    def setUp(self):
        ab.snapshot.cache_clear()
        self.addCleanup(ab.snapshot.cache_clear)
        self.user = User.objects.create_user("forecaster", password="Test-pass-123!")
        UserProfile.objects.create(user=self.user, role=Role.FORECASTER, clearance=Classification.RESTRICTED)
        self.client.force_login(self.user)

    def test_page_is_served_here_without_iframe(self):
        r = self.client.get(reverse("operations:opwx"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "<iframe")
        self.assertNotContains(r, "onrender.com")
        self.assertContains(r, "12 / 12")
        self.assertContains(r, "성남(서울공항)")
        self.assertContains(r, 'id="abMap"')
        self.assertContains(r, "js/airbase-map.js")
        self.assertContains(r, "예시(합성)")

    def test_page_renders_without_snapshot(self):
        with mock.patch.object(ab, "DATA_FILE", Path("no-such-file.json")):
            ab.snapshot.cache_clear()
            r = self.client.get(reverse("operations:opwx"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "자료 없음")

    def test_climate_page_is_native_and_old_url_redirects(self):
        self.assertRedirects(self.client.get(reverse("operations:opwx_climate")), reverse("climate:airbase"))
        page = self.client.get(reverse("climate:airbase"))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "<iframe")
        self.assertNotContains(page, "onrender.com")
