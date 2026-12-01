from django.core.paginator import Paginator
from django.db.models import F
from django.shortcuts import get_object_or_404, render
from django.http import FileResponse, Http404

from assistant.agents.orchestrator import CONF_LABEL
from core.utils import audit, get_profile, load_plugin, platform_setting

from . import rag
from .models import DataType, Document, DocType


GPT_EXAMPLES = [
    "지침상 시정 관측 방법은?",
    "복사안개가 생기는 조건은?",
    "뇌우가 접근하면 지상작업은 언제 중지하나?",
    "내일 06~09시 청주기지 훈련비행 가능한가?",
]


def search(request):
    """기상GPT: 질문이 없거나 ask=1 이면 대화형 화면, 검색어만 있으면 기존 문서 검색 목록 (FR-02)."""
    q = request.GET.get("q", "").strip()[:200]
    types = request.GET.getlist("type")
    profile = get_profile(request.user)
    hits = []
    ai_answer = ai_status = ""
    sources = []
    combined = bool(q and request.GET.get("ask") == "1")
    if q:
        store = load_plugin(platform_setting("SEARCH_BACKEND"))
        hits = store.search(q, clearance=profile.clearance, data_types=types or None, k=20,
                            include_repository_pdfs=True)
        audit(request, "search", q, types=types, hits=len(hits))
        if not combined and request.GET.get("ai") == "1" and rag.enabled():
            try:
                evidence = rag.search(q, profile.clearance, types)
                if evidence:
                    ai_answer = rag.answer(q, evidence)
                    sources = [(hit.entry, hit.entry.url.partition("#page=")[2]) for hit in evidence]
                else:
                    ai_status = "답변에 사용할 수 있는 색인 문서가 없습니다."
            except (OSError, ValueError, KeyError, IndexError):
                ai_status = "AI 답변 서버에 연결할 수 없습니다. 아래 검색 결과를 확인하세요."
    return render(request, "knowledge/search.html", {
        "q": q, "types": types, "type_choices": DataType.choices,
        "hits": [(h, h.snippet(q)) for h in hits],
        "ai_enabled": rag.enabled(), "ai_answer": ai_answer,
        "ai_status": ai_status, "sources": sources, "ai_cloudflare": rag.uses_cloudflare(),
        "combined": combined, "conf_label": CONF_LABEL, "examples": GPT_EXAMPLES,
    })


def board(request):
    profile = get_profile(request.user)
    qs = Document.objects.filter(doc_type=DocType.ARTICLE, classification__lte=profile.clearance)
    page = Paginator(qs, 15).get_page(request.GET.get("page"))
    return render(request, "knowledge/board.html", {"page": page})


def detail(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    if not can_read(request, doc):
        audit(request, "access_denied", f"document:{pk}")
        raise Http404
    Document.objects.filter(pk=pk).update(views=F("views") + 1)
    return render(request, "knowledge/detail.html", {"doc": doc})


def pdf(request, pk):
    doc = get_object_or_404(
        Document, pk=pk, classification__lte=get_profile(request.user).clearance,
    )
    if not can_read(request, doc) or not doc.attachment or not doc.attachment.name.lower().endswith(".pdf"):
        raise Http404
    return _attachment(doc, content_type="application/pdf")


def document_media(request, name):
    doc = Document.objects.filter(attachment=f"docs/{name}").order_by("-classification").first()
    if doc is None or not can_read(request, doc):
        raise Http404
    return _attachment(doc, as_attachment=True)


def can_read(request, doc):
    return doc.classification <= get_profile(request.user).clearance


def _attachment(doc, **options):
    try:
        attachment = doc.attachment.open("rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(attachment, **options)
    response["Cache-Control"] = "private, no-store"
    return response
