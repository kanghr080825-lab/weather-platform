import json

from django.http import HttpResponseBadRequest, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.utils import audit
from review.models import Confidence, Draft, DraftKind, DraftRevision, Status

from .agents.orchestrator import CONF_LABEL, answer, answer_events
from .models import ChatMessage, ChatSession

MAX_QUESTION = 1000
EXAMPLES = [
    "내일 06~09시 청주기지 훈련비행 가능한가?",
    "지금 전 기지 실황 알려줘",
    "서산 주변 레이더 강수역 이동 상황은?",
    "안개 예보 지침에서 복사안개 조건은?",
    "내일 오전 청주 시정 예보와 지침상 시정 관측 방법을 알려줘.",
    "정시 브리핑 초안 만들어줘",
]


def _session(request, create=True):
    sid = request.session.get("chat_session_id")
    s = ChatSession.objects.filter(pk=sid, user=request.user).first() if sid else None
    if s is None and create:
        s = ChatSession.objects.create(user=request.user)
        request.session["chat_session_id"] = s.pk
    return s


def chat(request):
    if request.GET.get("new"):
        request.session.pop("chat_session_id", None)
        return redirect("assistant:chat")
    s = _session(request, create=False)
    msgs = [m.as_dict() for m in s.messages.all()] if s else []
    return render(request, "assistant/chat.html", {
        "messages_json": msgs, "examples": EXAMPLES, "prefill": request.GET.get("q", "")[:MAX_QUESTION],
        "conf_label": CONF_LABEL,
    })


@require_POST
def api_ask(request):
    try:
        question = json.loads(request.body or "{}").get("question", "").strip()
    except json.JSONDecodeError:
        return HttpResponseBadRequest("invalid json")
    if not question or len(question) > MAX_QUESTION:
        return JsonResponse({"error": f"질문은 1~{MAX_QUESTION}자로 입력하세요."}, status=400)
    s = _session(request)
    if not s.title:
        s.title = question[:100]
        s.save(update_fields=["title"])
    ChatMessage.objects.create(session=s, role="user", content=question)
    if "application/x-ndjson" in request.headers.get("Accept", ""):
        def stream():
            for event, value in answer_events(question, request.user):
                if event == "result":
                    value = _save_answer(request, s, question, value)
                yield json.dumps({"event": event, "data": value}, ensure_ascii=False) + "\n"

        return StreamingHttpResponse(stream(), content_type="application/x-ndjson",
                                     headers={"Cache-Control": "no-store, no-transform"})
    return JsonResponse(_save_answer(request, s, question, answer(question, request.user)))


def _save_answer(request, session, question, result):
    draft_link = result.pop("draft_link")
    msg = ChatMessage.objects.create(session=session, role="assistant", **result)
    audit(request, "ask", question[:200], message=msg.pk, intents=result["intents"],
          confidence=result["confidence"], evidence=len(result["evidence"]), backend=result["backend"])
    data = msg.as_dict()
    data["draft_link"] = draft_link
    return data


@require_POST
def request_review(request, pk):
    """답변 → 예보관 검토 요청 (설계서 6.4 답변에서 바로 검토 요청)."""
    msg = get_object_or_404(ChatMessage, pk=pk, role="assistant", session__user=request.user)
    question = msg.session.messages.filter(role="user", created_at__lte=msg.created_at).last()
    conf = msg.confidence if msg.confidence in Confidence.values else Confidence.MEDIUM
    draft = Draft.objects.create(
        kind=DraftKind.ANSWER, title=f"[질의 답변] {(question.content if question else '')[:80]}",
        body=f"질의: {question.content if question else ''}\n\n{msg.content}", evidence=msg.evidence,
        confidence=conf, status=Status.IN_REVIEW, created_by=request.user, source_message=msg,
    )
    DraftRevision.objects.create(draft=draft, version=1, body=draft.body, edited_by=request.user, action="create")
    audit(request, "review_request", f"draft:{draft.pk}", message=msg.pk)
    return JsonResponse({"draft": draft.pk, "url": reverse("review:detail", args=[draft.pk])})


def history(request):
    sessions = ChatSession.objects.filter(user=request.user).prefetch_related("messages")[:30]
    return render(request, "assistant/history.html", {"sessions": sessions})


def open_session(request, pk):
    s = get_object_or_404(ChatSession, pk=pk, user=request.user)
    request.session["chat_session_id"] = s.pk
    return redirect("assistant:chat")
