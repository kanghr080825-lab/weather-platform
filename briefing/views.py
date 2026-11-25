"""일일 기상 브리핑 화면과 편집 API.

- 열람: 로그인한 사용자 누구나.
- 생성·칸 수정·그리기·배경 업로드·검토 요청: 예보관(can_approve)만, 검토 요청 전(초안·반려) 상태에서만.
- 승인·반려·배포: 예보관만 (review.services.transition 이 권한을 확인한다).
"""
import io
import json
import re

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from PIL import Image, UnidentifiedImageError

from core.utils import audit, get_profile
from review import services as review_services
from review.models import Confidence, Draft, DraftKind, DraftRevision, Status

from . import services
from .models import BriefingDoc

EDIT_STATES = (Status.DRAFT, Status.REJECTED)
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
ALLOWED_FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
MAX_OBJECTS = 400
OBJECT_TYPES = {"pen", "line", "arrow", "rect", "ell", "text"}
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _forecaster(request):
    return get_profile(request.user).can_approve


def _editable(request, doc):
    return _forecaster(request) and doc.draft.status in EDIT_STATES


def _json_error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def _evidence(ctx):
    items = []
    for kind, frame in (("위성", ctx["sat"]), ("레이더", ctx["rad"])):
        if frame is not None:
            items.append({"kind": kind, "title": frame.product, "time": frame.valid_time.isoformat()})
    items.append({"kind": "임무 일정", "title": f"{len(ctx['srows'])}건 · 기상 영향 판정", "time": ""})
    return items


def _new_doc(user, day):
    _vals, ctx = services.collect(day)
    draft = Draft.objects.create(kind=DraftKind.DAILY, title=f"{day:%m/%d} 일일 기상 브리핑", body="",
                                 evidence=_evidence(ctx), confidence=Confidence.HIGH, created_by=user)
    doc = BriefingDoc.objects.create(draft=draft, date=day)
    body = services.body_text(doc)
    draft.body = body
    draft.save(update_fields=["body"])
    DraftRevision.objects.create(draft=draft, version=1, body=body, edited_by=user, action="create")
    return doc


def list_view(request):
    today = timezone.localdate()
    docs = BriefingDoc.objects.select_related("draft")[:60]
    return render(request, "briefing/list.html", {
        "docs": docs, "today": today, "can_create": _forecaster(request),
        "has_today": BriefingDoc.objects.filter(date=today).exists(),
    })


@require_POST
def create(request):
    if not _forecaster(request):
        raise PermissionDenied("예보관만 브리핑을 만들 수 있습니다.")
    today = timezone.localdate()
    doc = BriefingDoc.objects.filter(date=today).first()
    if doc is None:
        doc = _new_doc(request.user, today)
        audit(request, "briefing_create", f"doc:{doc.pk}")
        messages.success(request, "오늘의 일일 기상 브리핑 초안을 만들었습니다. 칸을 확인하고 검토 요청하세요.")
    return redirect("briefing:editor", pk=doc.pk)


def editor(request, pk):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    status = doc.draft.status
    frozen = status not in EDIT_STATES
    editable = _editable(request, doc)
    view = services.build_view(doc, frozen=frozen, editable=editable)
    meta = {"docId": doc.pk, "base": reverse("briefing:editor", args=[doc.pk]), "editable": editable,
            "frozen": frozen, "pageW": view["page_w"], "pageH": view["page_h"]}
    return render(request, "briefing/editor.html", {
        "doc": doc, "view": view, "pages": view["pages"], "status": status, "editable": editable,
        "frozen": frozen, "can_approve": _forecaster(request), "drawings": services.drawings_for(doc),
        "meta": meta, "base_map": view["base_map"],
    })


def _payload(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return None


@require_POST
def field(request, pk):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    if not _editable(request, doc):
        return _json_error("지금은 수정할 수 없습니다 (예보관 · 초안·반려 상태에서만).", 403)
    payload = _payload(request)
    if payload is None:
        return _json_error("잘못된 요청입니다.")
    key = str(payload.get("key", ""))
    value = services.clean_text(payload.get("value", ""))
    auto_map = services.auto_values(doc.date)
    if key not in auto_map:
        return _json_error("알 수 없는 칸입니다.")
    auto = auto_map[key]["value"]
    if value == auto:
        doc.overrides.pop(key, None)
    else:
        doc.overrides[key] = value
    doc.save(update_fields=["overrides", "updated_at"])
    return JsonResponse({"key": key, "value": value, "auto": auto, "ovr": key in doc.overrides})


@require_POST
def field_reset(request, pk):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    if not _editable(request, doc):
        return _json_error("지금은 수정할 수 없습니다.", 403)
    payload = _payload(request)
    if payload is None:
        return _json_error("잘못된 요청입니다.")
    key = str(payload.get("key", ""))
    auto_map = services.auto_values(doc.date)
    if key not in auto_map:
        return _json_error("알 수 없는 칸입니다.")
    doc.overrides.pop(key, None)
    doc.save(update_fields=["overrides", "updated_at"])
    auto = auto_map[key]["value"]
    return JsonResponse({"key": key, "value": auto, "auto": auto, "ovr": False})


def _num(value, lo, hi, default=0.0):
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = default
    return round(min(max(v, lo), hi), 1)


def _pt(p):
    if isinstance(p, (list, tuple)) and len(p) >= 2:
        return [_num(p[0], 0, services.PAGE_W), _num(p[1], 0, services.PAGE_H)]
    return None


def _clean_object(o):
    """그리기 개체 하나를 검사해 안전한 형태로 바꾼다. 맞지 않으면 None."""
    if not isinstance(o, dict) or o.get("t") not in OBJECT_TYPES:
        return None
    color = o.get("c") if isinstance(o.get("c"), str) and COLOR_RE.match(o.get("c")) else "#e2574c"
    sw = _num(o.get("sw", 3), 1, 24, 3)
    t = o["t"]
    if t == "pen":
        pts = [q for q in (_pt(p) for p in list(o.get("pts", []))[:2000]) if q]
        return {"t": "pen", "pts": pts, "c": color, "sw": sw} if len(pts) >= 2 else None
    if t in ("line", "arrow"):
        return {"t": t, "x1": _num(o.get("x1"), 0, services.PAGE_W), "y1": _num(o.get("y1"), 0, services.PAGE_H),
                "x2": _num(o.get("x2"), 0, services.PAGE_W), "y2": _num(o.get("y2"), 0, services.PAGE_H),
                "c": color, "sw": sw}
    if t == "rect":
        return {"t": "rect", "x": _num(o.get("x"), 0, services.PAGE_W), "y": _num(o.get("y"), 0, services.PAGE_H),
                "rw": _num(o.get("rw"), -services.PAGE_W, services.PAGE_W),
                "rh": _num(o.get("rh"), -services.PAGE_H, services.PAGE_H), "c": color, "sw": sw}
    if t == "ell":
        return {"t": "ell", "cx": _num(o.get("cx"), 0, services.PAGE_W), "cy": _num(o.get("cy"), 0, services.PAGE_H),
                "rx": _num(o.get("rx"), 0, services.PAGE_W), "ry": _num(o.get("ry"), 0, services.PAGE_H),
                "c": color, "sw": sw}
    text = services.clean_text(o.get("s"), 200)
    if not text:
        return None
    return {"t": "text", "x": _num(o.get("x"), 0, services.PAGE_W), "y": _num(o.get("y"), 0, services.PAGE_H),
            "s": text, "z": _num(o.get("z", 24), 8, 96, 24), "c": color}


@require_POST
def drawing(request, pk, page):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    if not _editable(request, doc):
        return _json_error("지금은 그릴 수 없습니다.", 403)
    if not 1 <= page <= 5:
        return _json_error("쪽 번호가 올바르지 않습니다.", 404)
    payload = _payload(request)
    objects = payload.get("objects") if isinstance(payload, dict) else None
    if not isinstance(objects, list) or len(objects) > MAX_OBJECTS:
        return _json_error("그리기 개체가 올바르지 않습니다.")
    cleaned = [c for c in (_clean_object(o) for o in objects) if c]
    doc.drawings[str(page)] = cleaned
    doc.save(update_fields=["drawings", "updated_at"])
    return JsonResponse({"page": page, "count": len(cleaned)})


@require_POST
def cover_upload(request, pk):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    if not _editable(request, doc):
        return _json_error("지금은 배경을 바꿀 수 없습니다.", 403)
    upload = request.FILES.get("image")
    if upload is None:
        return _json_error("이미지 파일을 선택하세요.")
    if upload.size > MAX_IMAGE_BYTES:
        return _json_error("이미지는 8MB 이하만 올릴 수 있습니다.", 413)
    data = upload.read()
    try:
        Image.open(io.BytesIO(data)).verify()
        im = Image.open(io.BytesIO(data))
        im.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        return _json_error("이미지 파일을 읽을 수 없습니다.")
    fmt = im.format
    if fmt not in ALLOWED_FORMATS:
        return _json_error("PNG, JPEG, WEBP 파일만 올릴 수 있습니다.")
    if im.width * im.height > MAX_PIXELS:
        return _json_error("이미지 해상도가 너무 큽니다.")
    ext = ALLOWED_FORMATS[fmt]
    if fmt == "JPEG" and im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    buf = io.BytesIO()
    # 다시 저장하면서 위치 정보(EXIF 등)를 함께 지운다
    if fmt == "PNG":
        im.save(buf, format="PNG", optimize=True)
    else:
        im.save(buf, format=fmt, quality=90)
    if doc.cover_image:
        doc.cover_image.delete(save=False)
    doc.cover_image.save(f"cover_{timezone.now():%H%M%S}.{ext}", ContentFile(buf.getvalue()), save=False)
    doc.cover_transform = {"x": 0, "y": 0, "scale": 1}
    doc.save(update_fields=["cover_image", "cover_transform", "updated_at"])
    audit(request, "briefing_cover_upload", f"doc:{doc.pk}")
    return JsonResponse({"url": doc.cover_url, "transform": doc.cover_transform})


@require_POST
def cover_transform(request, pk):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    if not _editable(request, doc):
        return _json_error("지금은 배경을 바꿀 수 없습니다.", 403)
    payload = _payload(request)
    if not isinstance(payload, dict):
        return _json_error("잘못된 요청입니다.")
    doc.cover_transform = {"x": _num(payload.get("x"), -2000, 2000), "y": _num(payload.get("y"), -2000, 2000),
                           "scale": _num(payload.get("scale"), 0.3, 4, 1)}
    doc.save(update_fields=["cover_transform", "updated_at"])
    return JsonResponse({"transform": doc.cover_transform})


@require_POST
def cover_reset(request, pk):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    if not _editable(request, doc):
        return _json_error("지금은 배경을 바꿀 수 없습니다.", 403)
    if doc.cover_image:
        doc.cover_image.delete(save=False)
    doc.cover_image = ""
    doc.cover_transform = {}
    doc.save(update_fields=["cover_image", "cover_transform", "updated_at"])
    return JsonResponse({"url": "", "transform": {"x": 0, "y": 0, "scale": 1}})


@require_POST
def action(request, pk):
    doc = get_object_or_404(BriefingDoc.objects.select_related("draft"), pk=pk)
    draft = doc.draft
    name = request.POST.get("action", "")
    comment = request.POST.get("comment", "")
    try:
        if name == "submit":
            if not _forecaster(request):
                raise PermissionDenied("예보관만 검토 요청할 수 있습니다.")
            if draft.status not in EDIT_STATES:
                raise ValidationError("초안 또는 반려 상태에서만 검토 요청할 수 있습니다.")
            body = services.freeze(doc)
            review_services.edit(draft, request.user, body, "칸 값 반영 (검토 요청 스냅샷)")
            review_services.transition(draft, "submit", request.user, comment)
        elif name in ("approve", "reject", "publish"):
            review_services.transition(draft, name, request.user, comment)
        else:
            raise ValidationError("알 수 없는 동작입니다.")
        messages.success(request, f"처리 완료: {draft.get_status_display()}")
        audit(request, f"briefing_{name}", f"doc:{doc.pk}", version=draft.version, comment=comment[:200])
    except (ValidationError, PermissionDenied) as e:
        messages.error(request, e.messages[0] if hasattr(e, "messages") else str(e))
    return redirect("briefing:editor", pk=pk)
