"""색인 파이프라인 (설계서 4.2 ⑤): 문서 청킹 · 영상 캡션 · 예보문 → IndexEntry.

숫자(관측·수치예보 값)는 색인하지 않는다 — 에이전트가 도구로 정확히 조회한다 (설계서 4장 핵심 원칙).
"""
import re

from django.db import transaction
from django.urls import reverse

from .models import DataType, DocType, IndexEntry
from .search import is_suspicious

CHUNK_CHARS = 400


def chunk_text(text, size=CHUNK_CHARS):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) > size:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n{p}".strip()
        while len(cur) > size * 1.5:
            chunks.append(cur[:size])
            cur = cur[size:]
    if cur:
        chunks.append(cur)
    return chunks


@transaction.atomic
def _replace(source_model, source_id, rows):
    IndexEntry.objects.filter(source_model=source_model, source_id=source_id).delete()
    objs = []
    for i, row in enumerate(rows):
        row.setdefault("blocked", is_suspicious(row["text"]))
        objs.append(IndexEntry(source_model=source_model, source_id=source_id, chunk_no=i, **row))
    IndexEntry.objects.bulk_create(objs)
    return len(objs)


def index_document(doc):
    dtype = DataType.CASE if doc.doc_type == DocType.CASE else DataType.DOC
    url = reverse("knowledge:detail", args=[doc.pk])
    paginated = doc.body.startswith("\f")
    pages = doc.body[1:].split("\f") if paginated else [doc.body]
    rows = []
    for page, body in enumerate(pages, start=1):
        page_url = url
        if paginated and doc.attachment:
            page_url = reverse("knowledge:pdf", args=[doc.pk]) + f"#page={page}"
        for chunk in chunk_text(body):
            rows.append(dict(
                data_type=dtype, title=doc.title, url=page_url, text=chunk,
                valid_time=doc.published_at, station=doc.station,
                source=doc.source or doc.get_doc_type_display(),
                classification=doc.classification,
            ))
    return _replace("knowledge.Document", doc.pk, rows)


def index_image(img):
    if not img.caption:
        return 0
    url = reverse("imagery:radar" if img.kind == "radar" else "imagery:satellite")
    row = dict(data_type=img.kind, title=f"{img.get_kind_display()} {img.product} 분석", url=url,
               text=img.caption, valid_time=img.valid_time, west=img.west, south=img.south, east=img.east,
               north=img.north, variable=img.product, source=img.source, classification=img.classification)
    return _replace("imagery.ImageProduct", img.pk, [row])


def index_forecast(fc):
    url = reverse("forecasts:taf" if fc.kind == "TAF" else "forecasts:national")
    row = dict(data_type=DataType.FORECAST, title=fc.title, url=url, text=fc.text, valid_time=fc.valid_from,
               issue_time=fc.issue_time, station=fc.station, source=fc.issued_by, classification=fc.classification)
    return _replace("forecasts.Forecast", fc.pk, [row])


def reindex_all():
    from forecasts.models import Forecast
    from imagery.models import ImageProduct

    from .models import Document

    IndexEntry.objects.all().delete()
    n = sum(index_document(d) for d in Document.objects.all())
    n += sum(index_image(i) for i in ImageProduct.objects.exclude(caption=""))
    n += sum(index_forecast(f) for f in Forecast.objects.all())
    return n
