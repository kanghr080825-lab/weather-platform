from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.utils import audit, get_profile

from . import services
from .models import Draft, Status


def draft_list(request):
    status = request.GET.get("status") or ""
    qs = Draft.objects.select_related("created_by", "reviewer")
    if status:
        qs = qs.filter(status=status)
    return render(request, "review/list.html", {
        "drafts": qs[:100], "status": status, "statuses": Status.choices,
    })


def draft_detail(request, pk):
    draft = get_object_or_404(Draft, pk=pk)
    return render(request, "review/detail.html", {
        "draft": draft, "revisions": draft.revisions.select_related("edited_by")[:20],
        "can_approve": get_profile(request.user).can_approve,
    })


@require_POST
def draft_action(request, pk):
    draft = get_object_or_404(Draft, pk=pk)
    action = request.POST.get("action")
    comment = request.POST.get("comment", "")
    try:
        if action == "save":
            services.edit(draft, request.user, request.POST.get("body", draft.body), comment)
            messages.success(request, f"수정 저장 (v{draft.version})")
        else:
            services.transition(draft, action, request.user, comment)
            messages.success(request, f"처리 완료: {draft.get_status_display()}")
        audit(request, f"review_{action}", f"draft:{draft.pk}", version=draft.version, comment=comment[:200])
    except (ValidationError, PermissionDenied) as e:
        messages.error(request, e.messages[0] if hasattr(e, "messages") else str(e))
    return redirect("review:detail", pk=pk)


@require_POST
def generate_briefing(request):
    draft = services.build_briefing(user=request.user)
    audit(request, "briefing_generate", f"draft:{draft.pk}")
    messages.success(request, "정시 브리핑 초안을 만들었습니다. 검토 후 승인하세요.")
    return redirect("review:detail", pk=draft.pk)
