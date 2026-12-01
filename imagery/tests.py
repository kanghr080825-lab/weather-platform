import tempfile
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from imagery.management.commands.ingest_satellite import parse_name, product_name
from imagery.models import ImageKind, ImageProduct


def _png(path: Path, color: tuple[int, int, int]) -> None:
    Image.new("RGB", (4, 4), color).save(path, "PNG")


class AnalogAnalysisTests(TestCase):
    @override_settings(DEMO_AUTO_LOGIN=False)
    def test_selected_time_selects_the_matching_analysis(self):
        self.client.force_login(get_user_model().objects.create_user("chart-reader"))
        with patch("imagery.analog.analog_drive.configured", return_value=True), patch(
            "imagery.analog.analog_drive.catalog",
            return_value=(
                dict.fromkeys(("2026030100", "2026111915", "2026111918", "2026111921", "2026112021")),
                {"neighbors": {
                    "2026030100": [["2026111921", .9]],
                    "2026111915": [["2026030100", .9]],
                    "2026111918": [["2026030100", .9]],
                    "2026111921": [["2026030100", .9]],
                    "2026112021": [["2026111921", .9]],
                }},
            ),
        ):
            url = reverse("core:analog_chart")
            march = self.client.get(url, {"date": "2026-03-01"})
            self.assertContains(march, "983 hPa")
            november = self.client.get(url, {"date": "2026-11-20", "t": "2026111921"})
            self.assertContains(november, "980 hPa")
            earlier = self.client.get(url, {"date": "2026-11-20", "t": "2026111915"})
            self.assertContains(earlier, "이미지 자동 분석")
            self.assertNotContains(earlier, "980 hPa")
            self.assertEqual(earlier.context["available_days"], ["2026-03-01", "2026-11-20"])
            missing = self.client.get(url, {"date": "2026-11-21"})
            self.assertNotEqual(missing.context["day"], "2026-11-21")


class ParseNameTests(TestCase):
    def test_gk2a_name_gives_band_and_utc_time(self):
        band, t = parse_name("gk2a_ami_le1b_rgb-s-true_ea020lc_202611170130.srv.png")
        self.assertEqual(band, "rgb-s-true")
        self.assertEqual(t, datetime(2026, 11, 17, 1, 30, tzinfo=timezone.utc))

    def test_duplicate_suffix_is_still_parsed(self):
        self.assertIsNotNone(parse_name("gk2a_ami_le1b_rgb-s-true_ea020lc_202611170210.srv (1).png"))

    def test_other_names_are_rejected(self):
        self.assertIsNone(parse_name("notes.png"))
        self.assertIsNone(parse_name("gk2a_ami_le1b_rgb-s-true_ea020lc_202611170210.srv.jpg"))

    def test_product_name_uses_korean_label_for_rgb(self):
        self.assertEqual(product_name("rgb-s-true"), "천연색 RGB(GK2A AMI)")
        self.assertEqual(product_name("ir105"), "GK2A AMI ir105")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class IngestSatelliteTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        _png(self.folder / "gk2a_ami_le1b_rgb-s-true_ea020lc_202611170130.srv.png", (10, 20, 30))
        _png(self.folder / "gk2a_ami_le1b_rgb-s-true_ea020lc_202611170140.srv.png", (40, 50, 60))
        # 같은 내용의 복사본은 한 번만 들어간다
        (self.folder / "gk2a_ami_le1b_rgb-s-true_ea020lc_202611170140.srv (1).png").write_bytes(
            (self.folder / "gk2a_ami_le1b_rgb-s-true_ea020lc_202611170140.srv.png").read_bytes())
        (self.folder / "readme.txt").write_text("무시", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self):
        out = StringIO()
        call_command("ingest_satellite", str(self.folder), stdout=out)
        return out.getvalue()

    def test_loads_unique_frames_as_satellite_products(self):
        self._run()
        frames = ImageProduct.objects.filter(kind=ImageKind.SATELLITE).order_by("valid_time")
        self.assertEqual([f.valid_time.strftime("%H%M") for f in frames], ["0130", "0140"])
        self.assertEqual(frames[0].product, "천연색 RGB(GK2A AMI)")
        self.assertTrue(frames[0].image.name.endswith("gk2a_202611170130.png"))

    def test_running_again_adds_nothing(self):
        self._run()
        self._run()
        self.assertEqual(ImageProduct.objects.filter(kind=ImageKind.SATELLITE).count(), 2)

    def test_missing_folder_is_a_command_error(self):
        with self.assertRaises(CommandError):
            call_command("ingest_satellite", str(self.folder / "없는폴더"))
