"""오케스트레이터 에이전트 (설계서 3장, 6장).

질의 이해 → 작업 분해(전문 에이전트 선택) → 각 에이전트 실행 → 결과 통합 → 근거 검증 → 신뢰도 등급.
수행 단계는 trace 로 남겨 화면에서 펼쳐볼 수 있게 한다 (설계서 6.4 실행 로그).
"""
import logging
import time
from datetime import timedelta
from http.client import HTTPException

from django.urls import reverse
from django.utils import timezone

from core.utils import get_profile
from knowledge import rag

from ..llm import GroundingError, TemplateBackend, get_backend
from .parser import parse
from .pdf import answer_pdf, answer_pdf_stream, split_question
from .specialists import AGENTS, AgentResult

log = logging.getLogger("platform")

CONF_LABEL = {"high": "높음", "medium": "보통", "low": "낮음"}


def plan(pq):
    steps = []
    now = timezone.now()
    if "report" in pq.intents:
        steps.append("report")
    if "impact" in pq.intents:  # 설계서 6.2 예시 시나리오 순서
        if pq.start <= now + timedelta(hours=1):
            steps.append("observation")
        if pq.end > now + timedelta(hours=1):
            steps.append("forecast")
        steps += ["imagery", "impact", "document"]
    if "observation" in pq.intents:
        steps.append("observation")
    if "forecast" in pq.intents and (pq.stations or len(pq.intents) == 1):
        steps.append("forecast")  # 지점 없는 '예보' 단어(예: '안개 예보 지침')는 문서 질의로 본다
    if "imagery" in pq.intents:
        steps.append("imagery")
    if "document" in pq.intents:
        steps.append("document")
    if not steps:
        steps = ["observation", "document"] if pq.stations else ["document"]
    seen = set()
    return [s for s in steps if not (s in seen or seen.add(s))]


def grade_confidence(results):
    """설계서 8.2: 높음(근거 일치·최신) / 보통(일부 부족·불일치) / 낮음(근거 없음·자료 지연)."""
    evidence = [e for r in results for e in r.evidence]
    if not evidence:
        return "low"
    if any(r.stale for r in results) and len(evidence) <= 1:
        return "low"
    if any(r.missing or r.stale for r in results):
        return "medium"
    return "high"


def answer(text, user):
    _, result = next(answer_events(text, user, stream_pdf=False))
    return result


def answer_events(text, user, *, stream_pdf=True):
    t0 = time.monotonic()
    profile = get_profile(user)
    ctx = {"user": user, "clearance": profile.clearance, "role": profile.role}
    weather_question, pdf_question = split_question(text)
    if not rag.enabled():
        weather_question, pdf_question = text, ""
    pq = parse(weather_question or text)
    trace = [{"step": "질의 이해", "detail": pq.describe(), "ms": int((time.monotonic() - t0) * 1000)}]
    steps = plan(pq) if weather_question else []
    if pdf_question:
        steps = [step for step in steps if step != "document"]
    trace.append({"step": "작업 분해", "detail": {"agents": [AGENTS[s].name for s in steps]}, "ms": 0})

    results = []
    for key in steps:
        t = time.monotonic()
        agent = AGENTS[key]()
        try:
            r = agent.run(pq, ctx)
        except Exception as e:  # 한 에이전트 실패가 전체 답변을 막지 않게 한다
            log.exception("agent %s failed", key)
            r = AgentResult(agent.name, missing=[f"{agent.name} 오류: {type(e).__name__}"])
        results.append(r)
        trace.append({"step": agent.name, "detail": {"근거": len(r.evidence), "결측": r.missing},
                      "ms": int((time.monotonic() - t) * 1000)})

    confidence = grade_confidence(results)
    backend = get_backend()
    if confidence == "low":
        content = ("근거 자료가 없거나 지연되어 답변을 보류합니다. 예보관 연결을 요청하세요.\n"
                   + TemplateBackend().compose(pq, results, profile.role))
        backend_name = "withheld"
    else:
        try:
            content = backend.compose(pq, results, profile.role)
            backend_name = backend.name
        except GroundingError as e:
            trace.append({"step": "근거 검증", "detail": {"결과": "불일치 → 정형 답변으로 대체", "사유": str(e)}, "ms": 0})
            content = TemplateBackend().compose(pq, results, profile.role)
            backend_name = "template(fallback)"
            confidence = "medium"
        except Exception as e:
            trace.append({"step": "LLM 호출", "detail": {"결과": "실패 → 정형 답변", "사유": type(e).__name__}, "ms": 0})
            content = TemplateBackend().compose(pq, results, profile.role)
            backend_name = "template(fallback)"
    if pdf_question:
        started = time.monotonic()
        try:
            offset = sum(len(result.evidence) for result in results)
            if stream_pdf:
                pdf_text, pdf_result = yield from answer_pdf_stream(pdf_question, profile.clearance, offset)
            else:
                pdf_text, pdf_result = answer_pdf(pdf_question, profile.clearance, offset)
        except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError) as exc:
            log.warning("PDF answer failed: %s", type(exc).__name__)
            pdf_text = ""
            pdf_result = AgentResult("PDF 근거 검색", missing=["PDF 답변을 불러오지 못했습니다."])
        if results:
            backend_name = f"{backend_name} + PDF 검색"
            content = f"■ 기상자료\n{content}\n\n■ 문서 근거\n{pdf_text or pdf_result.missing[0]}"
        else:
            backend_name = "PDF 검색"
            content = pdf_text or pdf_result.missing[0]
        results.append(pdf_result)
        if not weather_question:
            confidence = grade_confidence(results)
        elif pdf_result.missing and confidence == "high":
            confidence = "medium"
        trace.append({"step": pdf_result.agent, "detail": {"근거": len(pdf_result.evidence),
                                                            "결측": pdf_result.missing},
                      "ms": int((time.monotonic() - started) * 1000)})
    if not content:
        content = "질의와 관련된 자료를 찾지 못했습니다. 지점·시간·요소를 넣어 다시 질문해 주세요."
        confidence = "low"

    trace.append({"step": "근거 검증·신뢰도", "detail": {"신뢰도": CONF_LABEL[confidence], "생성": backend_name}, "ms": 0})
    map_link = ""
    if weather_question and pq.stations:
        hour = max(0, int((pq.start - timezone.now()).total_seconds() // 3600))
        overlay = next((r.links["map_overlay"] for r in results if "map_overlay" in r.links), "")
        map_link = reverse("core:home") + f"?station={pq.stations[0].code}&hour={hour}" + (
            f"&mission={pq.mission.pk}" if pq.mission else "") + (f"&overlay={overlay}" if overlay else "")
    yield "result", {
        "content": content,
        "intents": pq.intents,
        "evidence": [e for r in results for e in r.evidence],
        "tables": [t for r in results for t in r.tables],
        "trace": trace,
        "confidence": confidence,
        "backend": backend_name,
        "map_link": map_link,
        "draft_link": next((r.links["draft"] for r in results if "draft" in r.links), ""),
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }
