import json

from django.http import HttpResponseBadRequest, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.utils import audit
from review.models import Confidence, Draft, DraftKind, DraftRevision, Status

from .agents.orchestrator import CONF_LABEL, answer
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
    result = answer(question, request.user)
    draft_link = result.pop("draft_link")
    msg = ChatMessage.objects.create(session=s, role="assistant", **result)
    audit(request, "ask", question[:200], message=msg.pk, intents=result["intents"],
          confidence=result["confidence"], evidence=len(result["evidence"]), backend=result["backend"])
    data = msg.as_dict()
    data["draft_link"] = draft_link
    return JsonResponse(data)


@require_POST
def api_chat(request):
    """기상GPT 대화형 답변 (NDJSON 스트리밍). body: {"question": str, "history": [{"role", "content"}, …]}"""
    import time

    from .agents import chat as gpt

    try:
        body = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return HttpResponseBadRequest("invalid json")
    question = str(body.get("question", "")).strip()
    history = [h for h in (body.get("history") or []) if isinstance(h, dict)][-12:]
    if not question or len(question) > MAX_QUESTION:
        return JsonResponse({"error": f"질문은 1~{MAX_QUESTION}자로 입력하세요."}, status=400)
    s = _session(request)
    if not s.title:
        s.title = question[:100]
        s.save(update_fields=["title"])
    ChatMessage.objects.create(session=s, role="user", content=question)
    kind = gpt.route(question)
    user = request.user

    def events():
        t0 = time.monotonic()
        yield {"t": "route", "route": kind}
        try:
            if kind == "document":
                state = {}
                yield from gpt.document_events(question, history, user, state)
                msg = ChatMessage.objects.create(
                    session=s, role="assistant", content=state["content"], intents=["document"],
                    evidence=state["evidence"], confidence=state["confidence"], backend=state["backend"],
                    elapsed_ms=gpt.elapsed(t0))
            else:
                result = gpt.weather_result(question, user)
                draft_link = result.pop("draft_link")
                msg = ChatMessage.objects.create(session=s, role="assistant", **result)
                data = msg.as_dict()
                data["draft_link"] = draft_link
                yield {"t": "message", "message": data}
            audit(request, "ask", question[:200], message=msg.pk, intents=msg.intents, confidence=msg.confidence,
                  evidence=len(msg.evidence), backend=msg.backend, route=kind)
            yield {"t": "done", "id": msg.pk, "backend": msg.backend, "confidence": msg.confidence,
                   "confidence_label": CONF_LABEL.get(msg.confidence, msg.confidence), "elapsed_ms": gpt.elapsed(t0)}
        except Exception:  # noqa: BLE001 — 스트림 중간 오류는 화면에 알리고 끝낸다
            gpt.log.exception("gpt chat failed")
            yield {"t": "error", "message": "답변을 만드는 중 오류가 났습니다. 잠시 뒤 다시 질문해 주세요."}

    response = StreamingHttpResponse((json.dumps(e, ensure_ascii=False) + "\n" for e in events()),
                                     content_type="application/x-ndjson; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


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
