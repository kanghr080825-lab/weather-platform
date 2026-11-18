"""예보 › 지도기반예보: 지점 지도 위에 위성·레이더 영상을 겹쳐 보는 전체화면 지도 테스트."""
import io
import shutil
import tempfile
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.models import Classification, Role, Station, UserProfile
from imagery.models import ImageKind, ImageProduct

MEDIA = tempfile.mkdtemp(prefix="mapfc-test-")


def png():
    buf = io.BytesIO()
    Image.new("RGBA", (4, 4), (255, 0, 0, 120)).save(buf, "PNG")
    return buf.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class MapForecastTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        Station.objects.create(code="K-59", icao="RKTU", name="청주", lat=36.717, lon=127.499, branch="AF", is_airbase=True)
        Station.objects.create(code="KMA-1", name="강릉(기상청)", lat=37.75, lon=128.89, branch="KMA", is_airbase=False)
        self.user = User.objects.create_user("mf", password="Test-pass-123!")
        UserProfile.objects.create(user=self.user, role=Role.FORECASTER, clearance=Classification.PUBLIC)
        self.client.force_login(self.user)
        self.url = reverse("forecasts:mapfc")

    def frame(self, kind, minutes_ago=0, bbox=(123.0, 32.0, 132.0, 41.0), classification=Classification.PUBLIC):
        t = timezone.now().replace(second=0, microsecond=0) - timedelta(minutes=minutes_ago)
        p = ImageProduct(kind=kind, product="테스트", valid_time=t, west=bbox[0], south=bbox[1], east=bbox[2], north=bbox[3],
                         classification=classification)
        p.image.save(f"{kind}_{t:%H%M}.png", ContentFile(png()), save=False)
        p.save()
        return p

    def cfg(self):
        return self.client.get(self.url).context["cfg"]

    def test_menu_entry_is_under_forecast_group(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        group = next(g for g in r.context["NAV"] if g["group"] == "예보")
        self.assertIn("지도기반예보", [l["label"] for l in group["links"]])
        self.assertEqual(r.context["NAV_CURRENT"]["label"], "지도기반예보")
        self.assertContains(r, 'id="mfMap"')
        self.assertContains(r, "js/mapfc.js")

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_extent_follows_radar_coverage(self):
        self.frame(ImageKind.RADAR, bbox=(123.5, 32.5, 131.5, 40.0))
        self.assertEqual(self.cfg()["extent"], [123.5, 32.5, 131.5, 40.0])

    def test_extent_falls_back_to_default_without_radar(self):
        self.frame(ImageKind.SATELLITE, bbox=(100.0, 20.0, 150.0, 50.0))  # 위성 범위가 아니라 레이더 범위를 쓴다
        d = self.cfg()
        self.assertEqual(d["extent"], list(settings.PLATFORM["MAP_BBOX"]))
        self.assertEqual(d["radar"]["frames"], [])
        self.assertContains(self.client.get(self.url), "자료 없음")

    def test_frames_for_both_layers_in_time_order(self):
        for m in (20, 10, 0):
            self.frame(ImageKind.RADAR, m)
            self.frame(ImageKind.SATELLITE, m)
        d = self.cfg()
        self.assertEqual(len(d["radar"]["frames"]), 3)
        self.assertEqual(len(d["satellite"]["frames"]), 3)
        times = [f["t"] for f in d["radar"]["frames"]]
        self.assertEqual(times, sorted(times))
        self.assertTrue(d["radar"]["frames"][0]["url"].endswith(".png"))

    def test_images_above_clearance_are_hidden(self):
        self.frame(ImageKind.RADAR, classification=Classification.RESTRICTED)
        self.assertEqual(self.cfg()["radar"]["frames"], [])

    def test_all_stations_are_listed_with_airbase_flag(self):
        stations = {s["code"]: s for s in self.cfg()["stations"]}
        self.assertEqual(set(stations), {"K-59", "KMA-1"})
        self.assertTrue(stations["K-59"]["airbase"])
        self.assertFalse(stations["KMA-1"]["airbase"])
        self.assertEqual(stations["KMA-1"]["name"], "강릉(기상청)")
