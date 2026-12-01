"""Route document questions to the existing PDF search and response service."""
import re

from knowledge import rag

from .specialists import AgentResult, evidence


DOCUMENT_QUERY = re.compile(r"지침|규정|교범|매뉴얼|문서|절차|관측\s*방법|발생\s*조건|발생\s*원인|정의|기준이\s*뭐|기준은")
WEATHER_QUERY = re.compile(r"예보|실황|현재|지금|전망|날씨|예상|몇\s*(?:도|시|m)|가능|영향|레이더|레이다|위성")
CLAUSE_BREAK = re.compile(r"[,，;]\s*|\s+(?:그리고|및)\s+|(?:와|과)\s+")
CITATION = re.compile(r"\[(\d+)\]")


def split_question(text):
    """Return a weather question and a PDF question without sending mixed context."""
    if not DOCUMENT_QUERY.search(text):
        return text, ""
    clauses = CLAUSE_BREAK.split(text.strip())
    document = [c for c in clauses if DOCUMENT_QUERY.search(c)]
    weather = [c for c in clauses if not DOCUMENT_QUERY.search(c)]
    if weather and WEATHER_QUERY.search(" ".join(weather)):
        return " ".join(weather), " ".join(document)
    if not WEATHER_QUERY.search(text):
        return "", text
    # A single clause explicitly asking what a document says is a document question.
    if re.search(r"(?:지침|규정|교범|문서)(?:상|에서|에\s*(?:따라|따르면|나온))", text):
        return "", text
    return text, ""


def _pdf_context(question, clearance):
    result = AgentResult("PDF 근거 검색")
    hits = rag.search(question, clearance, [])
    if not hits:
        result.missing.append("열람 가능한 PDF 근거를 찾지 못했습니다.")
    for hit in hits:
        entry = hit.entry
        page = entry.url.partition("#page=")[2]
        title = f"{entry.title} · PDF {page}쪽" if page.isdecimal() else entry.title
        result.evidence.append(evidence("PDF", title, entry.valid_time, entry.source, entry.url,
                                        hit.snippet(question), entry.data_type))
    return hits, result


def _renumber(content, hits, citation_offset):
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Empty PDF answer")

    def renumber(match):
        index = int(match[1])
        return f"[{index + citation_offset}]" if 1 <= index <= len(hits) else ""

    return CITATION.sub(renumber, content.strip())


def answer_pdf(question, clearance, citation_offset):
    hits, result = _pdf_context(question, clearance)
    if not hits:
        return "", result
    return _renumber(rag.answer(question, hits), hits, citation_offset), result


def answer_pdf_stream(question, clearance, citation_offset):
    hits, result = _pdf_context(question, clearance)
    if not hits:
        return "", result
    chunks = []
    for chunk in rag.answer_stream(question, hits):
        chunks.append(chunk)
        yield "delta", chunk
    return _renumber("".join(chunks), hits, citation_offset), result
