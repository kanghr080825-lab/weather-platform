from django.core.paginator import Paginator
from django.db.models import F
from django.shortcuts import get_object_or_404, render
from django.http import Http404

from core.utils import audit, get_profile, load_plugin, platform_setting

from .models import DataType, Document, DocType


def search(request):
    """기상기술자료·사례·예보문·영상 분석 통합 검색 (FR-02)."""
    q = request.GET.get("q", "").strip()
    types = request.GET.getlist("type")
    profile = get_profile(request.user)
    hits = []
    if q:
        store = load_plugin(platform_setting("SEARCH_BACKEND"))
        hits = store.search(q, clearance=profile.clearance, data_types=types or None, k=20)
        audit(request, "search", q, types=types, hits=len(hits))
    return render(request, "knowledge/search.html", {
        "q": q, "types": types, "type_choices": DataType.choices,
        "hits": [(h, h.snippet(q)) for h in hits],
    })


def board(request):
    profile = get_profile(request.user)
    qs = Document.objects.filter(doc_type=DocType.ARTICLE, classification__lte=profile.clearance)
    page = Paginator(qs, 15).get_page(request.GET.get("page"))
    return render(request, "knowledge/board.html", {"page": page})


def detail(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    if doc.classification > get_profile(request.user).clearance:
        audit(request, "access_denied", f"document:{pk}")
        raise Http404
    Document.objects.filter(pk=pk).update(views=F("views") + 1)
    return render(request, "knowledge/detail.html", {"doc": doc})
