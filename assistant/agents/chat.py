"""기상GPT 대화형 답변.

- 문서 질문(지침·절차·정의 등, 지점·시간 없는 일반 질문): 문서 근거를 찾아 AI 답변을 조각조각 흘려 보낸다(스트리밍).
  AI 답변 서버가 없으면(로컬 등) 찾은 문서 구절을 그대로 짧게 보여 준다.
- 기상 질문(지점·실황·예보·작전영향 등): 기존 오케스트레이터(orchestrator.answer)의 근거 기반 답변을 그대로 쓴다.
이벤트는 dict 로 내보내고, 화면(static/js/gpt.js)은 NDJSON 한 줄씩 받아 그린다.
  {"t": "route"} → {"t": "sources"} → {"t": "delta"}… → {"t": "done"}  /  기상: {"t": "message"} → {"t": "done"}
"""
import logging
import time

from core.utils import get_profile, load_plugin, platform_setting
from knowledge import rag

from .orchestrator import answer as orchestrate
from .parser import parse
from .pdf import split_question
from .specialists import evidence

log = logging.getLogger("platform")

WEATHER_INTENTS = {"observation", "forecast", "impact", "imagery", "report"}
NO_DOC = "관련 문서를 찾지 못했습니다. 지침 이름이나 기상 요소를 넣어 다시 물어봐 주세요."


def route(text):
    """'document' 또는 'weather'."""
    weather_q, doc_q = split_question(text)
    if doc_q and not weather_q:
        return "document"
    if doc_q and weather_q:
        return "weather"          # 섞인 질문은 오케스트레이터가 기상자료 + 문서 근거로 나눠 답한다
    pq = parse(text)
    if not pq.stations and not (set(pq.intents) & WEATHER_INTENTS):
        return "document"
    return "weather"


def _retrieval_query(question, history):
    """짧은 후속 질문('그럼 야간에는?')은 바로 앞 질문을 붙여 문서를 찾는다."""
    prev = [str(h.get("content") or "") for h in history or [] if h.get("role") == "user"]
    return f"{prev[-1]} {question}" if prev and len(question) < 40 else question


def _snippet(hit, question):
    return " ".join(hit.snippet(question).split())   # 줄바꿈이 섞이면 목록이 끊겨 보이므로 한 줄로


def _source(i, hit, question):
    entry = hit.entry
    page = entry.url.partition("#page=")[2]
    return {"n": i, "title": entry.title, "page": page if page.isdecimal() else "", "url": entry.url,
            "snippet": _snippet(hit, question)[:220]}


def _evidence(hit, question):
    entry = hit.entry
    page = entry.url.partition("#page=")[2]
    title = f"{entry.title} · PDF {page}쪽" if page.isdecimal() else entry.title
    return evidence("PDF" if page else "문서", title, entry.valid_time, entry.source, entry.url,
                    hit.snippet(question), entry.data_type)


def document_events(question, history, user, state):
    """문서 질문 답변 이벤트. state 에 저장용 결과(content·evidence·backend·confidence)를 채운다."""
    profile = get_profile(user)
    query = _retrieval_query(question, history)
    hits, text = [], []
    if rag.enabled():
        try:
            hits = rag.search(query, profile.clearance, [])
        except (OSError, ValueError, KeyError, IndexError) as exc:
            log.warning("RAG search failed: %s", type(exc).__name__)
    if hits:
        yield {"t": "sources", "items": [_source(i, h, question) for i, h in enumerate(hits, 1)]}
        try:
            for chunk in rag.answer_stream(question, hits, history):
                text.append(chunk)
                yield {"t": "delta", "text": chunk}
            state.update(backend="AI 문서 답변", confidence="high")
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            log.warning("RAG answer failed: %s", type(exc).__name__)
            if not text:
                hits = []          # 아래에서 문서 구절 답변으로 대신한다
            else:
                state.update(backend="AI 문서 답변(중단)", confidence="medium")
    if not hits:
        store = load_plugin(platform_setting("SEARCH_BACKEND"))
        hits = store.search(query, clearance=profile.clearance, k=3, include_repository_pdfs=True)
        if hits:
            yield {"t": "sources", "items": [_source(i, h, question) for i, h in enumerate(hits, 1)]}
            lines = ["AI 답변 서버가 연결되어 있지 않아, 관련 문서에서 찾은 내용을 그대로 보여 드립니다.", ""]
            lines += [f"- **{h.entry.title}**: {_snippet(h, question)} [{i}]" for i, h in enumerate(hits, 1)]
            chunk = "\n".join(lines)
            state.update(backend="문서 검색(AI 미연결)", confidence="medium")
        else:
            chunk = NO_DOC
            state.update(backend="문서 검색", confidence="low")
        text = [chunk]
        yield {"t": "delta", "text": chunk}
    state["content"] = "".join(text).strip() or NO_DOC
    state["evidence"] = [_evidence(h, question) for h in hits]


def weather_result(question, user):
    """기상 질문: 기존 오케스트레이터 결과(dict)."""
    return orchestrate(question, user)


def elapsed(t0):
    return int((time.monotonic() - t0) * 1000)
