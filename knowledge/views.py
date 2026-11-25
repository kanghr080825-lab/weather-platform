from django.core.paginator import Paginator
from django.contrib.auth.views import LoginView
from django.db.models import F
from django.shortcuts import get_object_or_404, render
from django.http import FileResponse, Http404
from django.urls import reverse_lazy

from core.middleware import demo_auto_login_enabled
from core.utils import audit, get_profile, load_plugin, platform_setting

from . import rag
from .models import DataType, Document, DocType, REPOSITORY_PDF_SOURCE


class DocumentLoginView(LoginView):
    next_page = reverse_lazy("knowledge:search")

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.cycle_key()
        self.request.session["knowledge_authenticated_user"] = str(form.get_user().pk)
        return response


def has_document_login(request):
    return request.user.is_authenticated and (
        not demo_auto_login_enabled()
        or request.session.get("knowledge_authenticated_user") == str(request.user.pk)
    )


def search(request):
    """기상기술자료·사례·예보문·영상 분석 통합 검색 (FR-02)."""
    q = request.GET.get("q", "").strip()[:200]
    types = request.GET.getlist("type")
    profile = get_profile(request.user)
    document_login = has_document_login(request)
    hits = []
    ai_answer = ai_status = ""
    sources = []
    if q:
        store = load_plugin(platform_setting("SEARCH_BACKEND"))
        hits = store.search(q, clearance=profile.clearance, data_types=types or None, k=20,
                            include_repository_pdfs=document_login)
        audit(request, "search", q, types=types, hits=len(hits))
        if request.GET.get("ai") == "1" and document_login and rag.enabled():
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
        "document_login": document_login,
        "ai_status": ai_status, "sources": sources, "ai_cloudflare": rag.uses_cloudflare(),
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
    return (
        doc.classification <= get_profile(request.user).clearance
        and (doc.source != REPOSITORY_PDF_SOURCE or has_document_login(request))
    )


def _attachment(doc, **options):
    try:
        attachment = doc.attachment.open("rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(attachment, **options)
    response["Cache-Control"] = "private, no-store"
    return response
