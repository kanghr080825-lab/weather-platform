"""iframe 없이 정적 문서를 페이지 안에 넣는 방식: 스타일 가두기, 본문 옮기기, 낙뢰예측 화면."""
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from forecasts import views as forecast_views

from .inline_doc import inline_page, scope_css
from .models import Classification, Role, UserProfile

LIGHTNING_INDEX = Path(settings.BASE_DIR) / "static" / "lightning" / "index.html"
LIGHTNING_PREVIEW = Path(settings.BASE_DIR) / "experiments" / "prediction-ui" / "preview.html"


class ScopeCssTests(SimpleTestCase):
    def test_root_and_body_become_the_scope(self):
        self.assertEqual(scope_css(":root{--a:1}"), ".lx-doc{--a:1}")
        self.assertEqual(scope_css("body{margin:0}"), ".lx-doc{margin:0}")
        self.assertEqual(scope_css("body > div{x:1}"), ".lx-doc > div{x:1}")

    def test_plain_selectors_are_prefixed(self):
        self.assertEqual(scope_css(".a .b, #c{d:e}"), ".lx-doc .a .b, .lx-doc #c{d:e}")

    def test_main_tag_maps_to_lx_main(self):
        self.assertEqual(scope_css("main{padding-top:24px}"), ".lx-doc .lx-main{padding-top:24px}")

    def test_media_rules_are_scoped_inside(self):
        self.assertEqual(scope_css("@media(max-width:680px){.a{x:1}}"), "@media(max-width:680px){.lx-doc .a{x:1}}")

    def test_keyframes_are_left_alone(self):
        self.assertEqual(scope_css("@keyframes p{from{x:1}to{x:2}}"), "@keyframes p{from{x:1}to{x:2}}")


class InlineDocTests(SimpleTestCase):
    def test_forecast_model_document_moves_body_and_rewrites_scripts(self):
        doc = inline_page(LIGHTNING_INDEX, "/static/lightning/")
        self.assertIn('id="current-button"', doc.html)
        self.assertIn('class="lx-main"', doc.html)
        self.assertNotIn("<main", doc.html)
        self.assertIn('src="/static/lightning/app.js"', doc.html)
        self.assertNotIn('src="app.js"', doc.html)
        self.assertNotIn("<link", doc.html)
        self.assertIn(".lx-doc", doc.css)

    def test_prediction_document_keeps_registry_script_first_and_scopes_styles(self):
        doc = inline_page(LIGHTNING_PREVIEW)
        self.assertTrue(doc.html.startswith("<script>const AIRPORT_REGISTRY_VERSION"))
        self.assertNotIn("<style", doc.html)
        self.assertIn(".lx-doc .station-map", doc.css)


class LightningMenuPageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("lightning-view", password="Test-pass-123!")
        UserProfile.objects.create(user=self.user, role=Role.FORECASTER, clearance=Classification.RESTRICTED)
        self.client.force_login(self.user)

    def test_menu_page_has_no_iframe(self):
        # '낙뢰예측모델' 메뉴 주소(/forecast/lightning/)는 core 화면이 연다
        r = self.client.get(reverse("forecasts:lightning"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "<iframe")
        self.assertContains(r, 'name="current-csrf"')

    def test_static_model_screen_is_inline_without_iframe(self):
        # forecasts 쪽 시안 화면은 같은 주소에 가려져 직접 호출해 확인한다
        request = RequestFactory().get("/forecast/lightning/")
        request.user = self.user
        r = forecast_views.lightning(request)
        self.assertEqual(r.status_code, 200)
        body = r.content.decode("utf-8")
        self.assertNotIn("<iframe", body)
        self.assertIn('id="current-button"', body)
        self.assertIn("/static/lightning/app.js", body)
