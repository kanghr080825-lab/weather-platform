"""기상전망(PPT 슬라이드 표출) 테스트. PowerPoint 변환기는 가짜로 대체한다."""
import io
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.models import Role, UserProfile

from .models import ConvertStatus, Outlook
from .services import ConvertError


def fake_converter(src, out_dir, width=1600):
    slides = []
    for n, title in [(1, "표지"), (2, "전망 종합"), (3, "")]:
        png = Path(out_dir) / f"slide-{n:03d}.png"
        Image.new("RGB", (160, 90), (255, 255, 255)).save(png, "PNG")
        slides.append((n, title, png))
    pdf = Path(out_dir) / "deck.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    return slides, pdf


def failing_converter(src, out_dir, width=1600):
    raise ConvertError("PowerPoint 없음")


def make_user(name, role):
    u = User.objects.create_user(name, password="Test-pass-123!")
    UserProfile.objects.create(user=u, role=role)
    return u


class OutlookTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.override = override_settings(MEDIA_ROOT=self.tmp.name)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.forecaster = make_user("fc", Role.FORECASTER)
        self.operator = make_user("op", Role.OPERATOR)

    def post(self, **extra):
        data = {"title": "'26년 11월 기상 전망", "period": "2026년 11월", "issued": "2026-10-21", "author": "기후예측담당",
                "pptx": SimpleUploadedFile("nov.pptx", b"PK fake pptx")}
        data.update(extra)
        return self.client.post(reverse("climate:outlook_upload"), data)

    def test_empty_page_renders(self):
        self.client.force_login(self.operator)
        r = self.client.get(reverse("climate:outlook"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "등록된 기상전망 자료가 없습니다")
        self.assertFalse(r.context["can_upload"])

    def test_upload_converts_and_shows_slides(self):
        self.client.force_login(self.forecaster)
        with mock.patch("climate.services.convert_pptx", fake_converter):
            r = self.post()
        item = Outlook.objects.get()
        self.assertRedirects(r, reverse("climate:outlook") + f"?id={item.pk}")
        self.assertEqual(item.status, ConvertStatus.READY)
        self.assertEqual(item.slides.count(), 3)
        self.assertTrue(item.pdf.name.endswith(".pdf"))  # PDF 자동 생성
        page = self.client.get(reverse("climate:outlook"))
        self.assertEqual(len(page.context["slide_data"]), 3)
        self.assertEqual([s.title for s in page.context["toc"]], ["표지", "전망 종합"])  # 제목 없는 쪽은 목차 제외
        self.assertContains(page, "기상전망(PDF)")

    def test_only_forecaster_or_admin_can_upload_and_delete(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.post().status_code, 403)
        self.assertEqual(Outlook.objects.count(), 0)
        self.client.force_login(self.forecaster)
        with mock.patch("climate.services.convert_pptx", fake_converter):
            self.post()
        item = Outlook.objects.get()
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(reverse("climate:outlook_delete", args=[item.pk])).status_code, 403)
        self.client.force_login(self.forecaster)
        self.client.post(reverse("climate:outlook_delete", args=[item.pk]))
        self.assertEqual(Outlook.objects.count(), 0)

    def test_rejects_wrong_file_type(self):
        self.client.force_login(self.forecaster)
        self.post(pptx=SimpleUploadedFile("macro.pptm", b"x"))
        self.assertEqual(Outlook.objects.count(), 0)

    def test_conversion_failure_keeps_file_and_falls_back_to_pdf(self):
        self.client.force_login(self.forecaster)
        with mock.patch("climate.services.convert_pptx", failing_converter):
            self.post()
            self.post(title="PDF 포함", pdf=SimpleUploadedFile("nov.pdf", b"%PDF-1.4"))
        plain = Outlook.objects.get(title="'26년 11월 기상 전망")
        with_pdf = Outlook.objects.get(title="PDF 포함")
        self.assertEqual((plain.status, with_pdf.status), (ConvertStatus.FAILED, ConvertStatus.PDF_ONLY))
        page = self.client.get(reverse("climate:outlook"), {"id": with_pdf.pk})
        self.assertContains(page, "PDF 새 창에서 열기")
