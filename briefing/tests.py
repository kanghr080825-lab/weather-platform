"""일일 기상 브리핑 테스트: 자동값·수정값·권한·그리기 검사·배경 업로드·승인 흐름·스냅샷."""
import io
import json
import tempfile
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.models import Classification, Role, UserProfile
from review.models import Status

from . import services
from .management.commands.seed_briefing import seed
from .models import AirQuality, Airspace, BriefingDoc, Schedule, WeeklyOutlook


def make_user(username, role):
    u = User.objects.create_user(username, password="Test-pass-123!")
    UserProfile.objects.create(user=u, role=role, clearance=Classification.RESTRICTED)
    return u


def png_bytes(size=(64, 40), fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGB", size, (30, 120, 200)).save(buf, format=fmt)
    return buf.getvalue()


class BriefingBase(TestCase):
    def setUp(self):
        self.fc = make_user("forecaster", Role.FORECASTER)
        self.op = make_user("operator", Role.OPERATOR)
        seed()

    def create_doc(self):
        self.client.force_login(self.fc)
        self.client.post(reverse("briefing:create"))
        return BriefingDoc.objects.get()

    def post_json(self, url, payload, user=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.post(url, json.dumps(payload), content_type="application/json")


class SampleDataTests(BriefingBase):
    def test_seed_is_repeatable(self):
        seed()
        seed()
        self.assertEqual(Schedule.objects.count(), 7)
        self.assertEqual(Airspace.objects.count(), 6)
        self.assertEqual(AirQuality.objects.count(), 6)
        self.assertEqual(WeeklyOutlook.objects.count(), 6)

    def test_seed_command_runs(self):
        call_command("seed_briefing", verbosity=0)
        self.assertEqual(Schedule.objects.count(), 7)

    def test_auto_values_cover_all_five_pages(self):
        vals = services.auto_values(timezone.localdate())
        for prefix in ("p1.", "p2.", "p3.", "p4.", "p5."):
            self.assertTrue(any(k.startswith(prefix) for k in vals), prefix)
        self.assertEqual(vals["p4.r0.subject"]["value"], "FERRY")
        self.assertEqual(len([k for k in vals if k.startswith("p5.d")]), 36)

    def test_narrow_schedule_slot_gets_weather_from_hourly_forecast(self):
        # 예보가 정시 값뿐이어도 18:06~18:30 같은 짧은 임무는 감싸는 정시 구간으로 조회되어야 한다
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from core.models import Station
        from forecasts.models import ForecastPoint
        from .models import Schedule as Sch
        kst = ZoneInfo("Asia/Seoul")
        from operations.models import MissionProfile
        MissionProfile.objects.create(name="훈련비행", keywords="비행훈련")
        st = Station.objects.create(code="K-2", icao="RKTN", name="대구", lat=35.894, lon=128.659,
                                    runways="13,31", branch="AF", is_airbase=True)
        # 날짜를 내일로 잡아 예보 시각이 항상 현재보다 뒤에 오도록 한다 (고정 날짜는 시간이 지나면 조회 구간에서 빠진다)
        day = timezone.localdate() + timedelta(days=1)
        valid = datetime(day.year, day.month, day.day, 18, 0, tzinfo=kst).astimezone(ZoneInfo("UTC"))
        ForecastPoint.objects.create(station=st, issue_time=valid - timedelta(hours=6), valid_time=valid,
                                     wind_dir=270, wind_speed_kt=8, visibility_m=9000, ceiling_ft=4000)
        Sch.objects.create(date=day, start=datetime(day.year, day.month, day.day, 18, 6).time(),
                           end=datetime(day.year, day.month, day.day, 18, 30).time(), base=st, subject="테스트", airspace="TEST-SLOT")
        row = next(r for r in services.schedule_rows(day) if r["airspace"] == "TEST-SLOT")
        self.assertNotEqual(row["weather"], "자료 없음")
        self.assertIn("kt", row["weather"])

    def test_impact_label_maps_to_class(self):
        self.assertEqual(services.impact_cls("가"), "imp-go")
        self.assertEqual(services.impact_cls("제한"), "imp-lim")
        self.assertEqual(services.impact_cls("불가"), "imp-nogo")
        self.assertEqual(services.impact_cls("판단불가"), "imp-unk")


class EditorTests(BriefingBase):
    def test_forecaster_creates_draft_and_opens_editor(self):
        doc = self.create_doc()
        self.assertEqual(doc.draft.kind, "daily")
        self.assertEqual(doc.draft.status, Status.DRAFT)
        self.assertIn("표지 제목", doc.draft.body)
        r = self.client.get(reverse("briefing:editor", args=[doc.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'data-key="p4.r0.time"')
        self.assertContains(r, 'contenteditable="true"')
        self.assertContains(r, 'id="bfDrawings"')

    def test_operator_can_view_but_not_edit(self):
        doc = self.create_doc()
        self.client.force_login(self.op)
        r = self.client.get(reverse("briefing:editor", args=[doc.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'contenteditable="true"')
        self.assertNotContains(r, 'class="rst"')

    def test_operator_cannot_create(self):
        self.client.force_login(self.op)
        self.client.post(reverse("briefing:create"))
        self.assertFalse(BriefingDoc.objects.exists())

    def test_creating_twice_on_same_day_reuses_doc(self):
        self.create_doc()
        self.client.post(reverse("briefing:create"))
        self.assertEqual(BriefingDoc.objects.count(), 1)

    def test_impact_cell_gets_color_class(self):
        doc = self.create_doc()
        r = self.client.get(reverse("briefing:editor", args=[doc.pk]))
        self.assertContains(r, "imp-")  # 가/제한/불가/판단불가 중 하나


class FieldEditTests(BriefingBase):
    def test_edit_stores_override_and_reset_restores_auto(self):
        doc = self.create_doc()
        url = reverse("briefing:field", args=[doc.pk])
        r = self.post_json(url, {"key": "p1.title", "value": " 기상 특보  "})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["value"], "기상 특보")
        self.assertTrue(data["ovr"])
        doc.refresh_from_db()
        self.assertEqual(doc.overrides["p1.title"], "기상 특보")

        r = self.post_json(reverse("briefing:field_reset", args=[doc.pk]), {"key": "p1.title"})
        self.assertEqual(r.json()["value"], "기상")
        doc.refresh_from_db()
        self.assertNotIn("p1.title", doc.overrides)

    def test_setting_auto_value_removes_override(self):
        doc = self.create_doc()
        url = reverse("briefing:field", args=[doc.pk])
        self.post_json(url, {"key": "p1.title", "value": "가"})
        self.post_json(url, {"key": "p1.title", "value": "기상"})
        doc.refresh_from_db()
        self.assertNotIn("p1.title", doc.overrides)

    def test_unknown_key_is_rejected(self):
        doc = self.create_doc()
        r = self.post_json(reverse("briefing:field", args=[doc.pk]), {"key": "../../etc", "value": "x"})
        self.assertEqual(r.status_code, 400)

    def test_operator_edit_is_forbidden(self):
        doc = self.create_doc()
        r = self.post_json(reverse("briefing:field", args=[doc.pk]), {"key": "p1.title", "value": "x"}, user=self.op)
        self.assertEqual(r.status_code, 403)

    def test_long_value_is_truncated(self):
        doc = self.create_doc()
        r = self.post_json(reverse("briefing:field", args=[doc.pk]), {"key": "p2.summary", "value": "가" * 900})
        self.assertEqual(len(r.json()["value"]), 300)


class DrawingTests(BriefingBase):
    def test_drawing_saved_and_cleaned(self):
        doc = self.create_doc()
        url = reverse("briefing:drawing", args=[doc.pk, 2])
        objects = [
            {"t": "pen", "pts": [[10, 10], [20, 25], [30, 40]], "c": "#ff0000", "sw": 4},
            {"t": "arrow", "x1": 1, "y1": 2, "x2": 300, "y2": 400, "c": "#00ff00", "sw": 3},
            {"t": "rect", "x": 5, "y": 5, "rw": 50, "rh": 30, "c": "not-a-color", "sw": 99},
            {"t": "text", "x": 100, "y": 120, "s": "  경계 강화  ", "z": 500, "c": "#0000ff"},
            {"t": "script", "x": 0},          # 허용되지 않은 종류: 버린다
            {"t": "text", "x": 0, "y": 0, "s": "   "},  # 빈 글자: 버린다
        ]
        r = self.post_json(url, {"objects": objects})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["count"], 4)
        doc.refresh_from_db()
        saved = doc.drawings["2"]
        self.assertEqual([o["t"] for o in saved], ["pen", "arrow", "rect", "text"])
        self.assertEqual(saved[2]["c"], "#e2574c")          # 잘못된 색은 기본색
        self.assertEqual(saved[2]["sw"], 24)                  # 굵기는 상한으로 자른다
        self.assertEqual(saved[3]["s"], "경계 강화")
        self.assertEqual(saved[3]["z"], 96)

    def test_bad_page_number_and_payload(self):
        doc = self.create_doc()
        self.assertEqual(self.client.post(reverse("briefing:drawing", args=[doc.pk, 9]),
                                          json.dumps({"objects": []}), content_type="application/json").status_code, 404)
        r = self.post_json(reverse("briefing:drawing", args=[doc.pk, 1]), {"objects": "nope"})
        self.assertEqual(r.status_code, 400)

    def test_operator_cannot_draw(self):
        doc = self.create_doc()
        r = self.post_json(reverse("briefing:drawing", args=[doc.pk, 1]), {"objects": []}, user=self.op)
        self.assertEqual(r.status_code, 403)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="bf-test-"))
class CoverTests(BriefingBase):
    def upload(self, doc, data, name="bg.png", ctype="image/png"):
        return self.client.post(reverse("briefing:cover", args=[doc.pk]), {"image": _named(data, name, ctype)})

    def test_png_upload_is_stored_and_transform_saved(self):
        doc = self.create_doc()
        r = self.upload(doc, png_bytes())
        self.assertEqual(r.status_code, 200)
        doc.refresh_from_db()
        self.assertTrue(doc.cover_image.name.endswith(".png"))
        self.assertEqual(doc.cover_transform, {"x": 0, "y": 0, "scale": 1})
        r = self.post_json(reverse("briefing:cover_transform", args=[doc.pk]), {"x": 12, "y": -7, "scale": 9})
        self.assertEqual(r.json()["transform"], {"x": 12.0, "y": -7.0, "scale": 4.0})

    def test_jpeg_is_reencoded_without_metadata(self):
        doc = self.create_doc()
        buf = io.BytesIO()
        Image.new("RGB", (30, 30), (1, 2, 3)).save(buf, format="JPEG", exif=b"Exif\x00\x00fake")
        self.upload(doc, buf.getvalue(), name="cover.jpg", ctype="image/jpeg")
        doc.refresh_from_db()
        self.assertTrue(doc.cover_image.name.endswith(".jpg"))
        saved = Image.open(doc.cover_image.path)
        self.assertNotIn("exif", saved.info)
        saved.close()

    def test_non_image_is_rejected(self):
        doc = self.create_doc()
        r = self.upload(doc, b"<script>alert(1)</script>", name="x.png", ctype="image/png")
        self.assertEqual(r.status_code, 400)
        doc.refresh_from_db()
        self.assertFalse(doc.cover_image)

    def test_reset_clears_custom_background(self):
        doc = self.create_doc()
        self.upload(doc, png_bytes())
        r = self.client.post(reverse("briefing:cover_reset", args=[doc.pk]))
        self.assertEqual(r.json()["url"], "")
        doc.refresh_from_db()
        self.assertFalse(doc.cover_image)


class ReviewFlowTests(BriefingBase):
    def action(self, doc, name, comment="", user=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.post(reverse("briefing:action", args=[doc.pk]), {"action": name, "comment": comment})

    def test_submit_freezes_values_and_locks_editing(self):
        doc = self.create_doc()
        self.post_json(reverse("briefing:field", args=[doc.pk]), {"key": "p4.note", "value": "검토용 문구"})
        self.action(doc, "submit")
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.IN_REVIEW)
        self.assertEqual(doc.snapshot["p4.note"], "검토용 문구")
        self.assertIn("검토용 문구", doc.draft.body)
        r = self.post_json(reverse("briefing:field", args=[doc.pk]), {"key": "p4.note", "value": "바뀜"})
        self.assertEqual(r.status_code, 403)
        r = self.client.get(reverse("briefing:editor", args=[doc.pk]))
        self.assertContains(r, "검토용 문구")
        self.assertNotContains(r, 'contenteditable="true"')

    def test_approve_then_publish_by_forecaster(self):
        doc = self.create_doc()
        self.action(doc, "submit")
        self.action(doc, "approve")
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.APPROVED)
        self.action(doc, "publish")
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.PUBLISHED)

    def test_reject_needs_reason_and_reopens_editing(self):
        doc = self.create_doc()
        self.action(doc, "submit")
        self.action(doc, "reject", comment="")
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.IN_REVIEW)  # 사유가 없어서 반려되지 않는다
        self.action(doc, "reject", comment="주간 예보 수정 필요")
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.REJECTED)
        r = self.post_json(reverse("briefing:field", args=[doc.pk]), {"key": "p1.title", "value": "재작성"})
        self.assertEqual(r.status_code, 200)

    def test_operator_cannot_submit_or_approve(self):
        doc = self.create_doc()
        self.action(doc, "submit", user=self.op)
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.DRAFT)
        self.action(doc, "submit", user=self.fc)
        self.action(doc, "approve", user=self.op)
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.IN_REVIEW)

    def test_unknown_action_is_rejected(self):
        doc = self.create_doc()
        self.action(doc, "delete")
        doc.refresh_from_db()
        self.assertEqual(doc.draft.status, Status.DRAFT)

    def test_list_page_renders(self):
        self.create_doc()
        self.client.force_login(self.op)
        r = self.client.get(reverse("briefing:list"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "일일 기상 브리핑")


def _named(data, name, ctype):
    from django.core.files.uploadedfile import SimpleUploadedFile
    return SimpleUploadedFile(name, data, content_type=ctype)


class MenuTests(BriefingBase):
    def test_briefing_menu_points_to_new_page(self):
        self.client.force_login(self.fc)
        r = self.client.get(reverse("core:home"))
        groups = {g["title"]: [(link["label"], link["href"]) for link in g["links"]] for g in r.context["MENU"]}
        self.assertIn(("브리핑도우미", reverse("briefing:list")), groups["AI 기상비서"])
