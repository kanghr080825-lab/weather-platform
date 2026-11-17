from datetime import date

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.models import Role
from core.utils import audit, get_profile

from .models import ConvertStatus, Outlook
from .services import create_outlook, validate_upload


def _can_upload(request):
    profile = get_profile(request.user)
    return request.user.is_staff or (profile and profile.role in (Role.FORECASTER, Role.ADMIN))


def outlook(request):
    """기후 › 기상전망: 담당자가 올린 PPT 를 슬라이드로 표출 + 과거 자료 조회."""
    items = list(Outlook.objects.all()[:60])
    current = None
    if request.GET.get("id", "").isdigit():
        current = next((o for o in items if o.pk == int(request.GET["id"])), None) or \
            Outlook.objects.filter(pk=request.GET["id"]).first()
    current = current or (items[0] if items else None)
    slides = list(current.slides.all()) if current else []
    return render(request, "climate/outlook.html", {
        "current": current, "slides": slides, "items": items,
        "slide_data": [{"n": s.number, "url": s.image.url, "title": s.title} for s in slides],
        "toc": [s for s in slides if s.title],
        "can_upload": _can_upload(request), "today": timezone.localdate(),
        "is_latest": bool(current and items and current.pk == items[0].pk),
        "Status": ConvertStatus,
    })


@require_POST
def outlook_upload(request):
    if not _can_upload(request):
        raise PermissionDenied
    p, files = request.POST, request.FILES
    pptx, pdf = files.get("pptx"), files.get("pdf")
    title, period = p.get("title", "").strip(), p.get("period", "").strip()
    errors = []
    if not title:
        errors.append("제목을 입력하세요.")
    if not period:
        errors.append("전망 대상 기간을 입력하세요.")
    try:
        issued = date.fromisoformat(p.get("issued", ""))
    except ValueError:
        issued = None
        errors.append("작성일이 올바르지 않습니다.")
    if not pptx:
        errors.append("PPT 파일을 선택하세요.")
    else:
        err = validate_upload(pptx, [".pptx"])
        if err:
            errors.append("PPT: " + err)
    if pdf:
        err = validate_upload(pdf, [".pdf"])
        if err:
            errors.append("PDF: " + err)
    if errors:
        for e in errors:
            messages.error(request, e)
        return redirect("climate:outlook")

    item = create_outlook(title=title[:100], period=period[:40], issued=issued, pptx=pptx, pdf=pdf,
                          author=p.get("author", "").strip()[:60], contact=p.get("contact", "").strip()[:40],
                          user=request.user)
    audit(request, "outlook_upload", item.title, status=item.status, slides=item.slides.count())
    if item.status == ConvertStatus.READY:
        messages.success(request, f"'{item.title}' 을(를) 올렸습니다. 슬라이드 {item.slides.count()}장으로 변환했습니다.")
    elif item.status == ConvertStatus.PDF_ONLY:
        messages.warning(request, f"슬라이드 변환에 실패해 PDF 로만 제공합니다. ({item.convert_log})")
    else:
        messages.error(request, f"슬라이드 변환에 실패했습니다. PDF 를 함께 올려 주세요. ({item.convert_log})")
    return redirect(reverse("climate:outlook") + f"?id={item.pk}")


@require_POST
def outlook_delete(request, pk):
    if not _can_upload(request):
        raise PermissionDenied
    item = get_object_or_404(Outlook, pk=pk)
    for s in item.slides.all():
        s.image.delete(save=False)
    item.pptx.delete(save=False)
    if item.pdf:
        item.pdf.delete(save=False)
    audit(request, "outlook_delete", item.title)
    messages.success(request, f"'{item.title}' 을(를) 삭제했습니다.")
    item.delete()
    return redirect("climate:outlook")
