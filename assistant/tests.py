import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from assistant.agents.orchestrator import answer
from assistant.agents.specialists import AgentResult
from assistant.models import ChatMessage
from core.models import Station
from knowledge.search import Hit


class UnifiedAnswerTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("weather-reader")
        self.hit = Hit(SimpleNamespace(
            title="지상기상관측지침", url="/knowledge/doc/11/pdf/#page=138",
            source="localLLM_data", data_type="doc", valid_time=None, text="시정 관측 방법",
        ), 0.9)

    def test_short_document_question_uses_pdf_and_cites_page(self):
        with patch("knowledge.rag.enabled", return_value=True), patch(
            "knowledge.rag.search", return_value=[self.hit],
        ) as search, patch("knowledge.rag.answer", return_value="문서 답변 [1]"):
            result = answer("복사안개 발생조건", self.user)
        search.assert_called_once_with("복사안개 발생조건", 0, [])
        self.assertEqual(result["content"], "문서 답변 [1]")
        self.assertEqual(result["evidence"][0]["url"], "/knowledge/doc/11/pdf/#page=138")

    def test_mixed_question_keeps_forecast_and_sends_only_document_clause(self):
        Station.objects.create(code="RKTU", name="청주", lat=36.7, lon=127.5)
        forecast = AgentResult(
            "예보 조회", headline=["청주 예보"], evidence=[{"title": "청주 지점 예보"}],
        )
        with patch("knowledge.rag.enabled", return_value=True), patch(
            "assistant.agents.specialists.ForecastAgent.run", return_value=forecast,
        ) as run_forecast, patch(
            "knowledge.rag.search", return_value=[self.hit],
        ) as search, patch("knowledge.rag.answer", return_value="문서 답변 [1] [3]") as generate:
            result = answer("내일 오전 청주 시정 예보와 지침상 시정 관측 방법을 알려줘.", self.user)
        question = "지침상 시정 관측 방법을 알려줘."
        search.assert_called_once_with(question, 0, [])
        generate.assert_called_once_with(question, [self.hit])
        self.assertEqual(run_forecast.call_args.args[0].stations[0].code, "RKTU")
        self.assertIn("청주 예보", result["content"])
        self.assertIn("문서 답변 [2]", result["content"])
        self.assertNotIn("[3]", result["content"])

    def test_weather_only_does_not_call_pdf_provider(self):
        with patch("knowledge.rag.enabled", return_value=True), patch(
            "knowledge.rag.search",
        ) as search:
            answer("청주 내일 오전 시정 예보", self.user)
        search.assert_not_called()

    def test_no_pdf_evidence_returns_a_clear_message(self):
        with patch("knowledge.rag.enabled", return_value=True), patch(
            "knowledge.rag.search", return_value=[],
        ), patch("knowledge.rag.answer") as generate:
            result = answer("복사안개 발생조건", self.user)
        generate.assert_not_called()
        self.assertEqual(result["confidence"], "low")
        self.assertIn("PDF 근거를 찾지 못했습니다", result["content"])

    def test_streamed_pdf_answer_retains_sources_and_persists_final_message(self):
        self.client.force_login(self.user)
        with patch("knowledge.rag.enabled", return_value=True), patch(
            "knowledge.rag.search", return_value=[self.hit],
        ), patch("knowledge.rag.answer_stream", return_value=iter(["시정 관측 ", "방법 [1] [9]"])):
            response = self.client.post(
                reverse("assistant:api_ask"), {"question": "지침상 시정 관측 방법은?"},
                content_type="application/json", HTTP_ACCEPT="application/x-ndjson",
            )
            self.assertTrue(response.streaming)
            self.assertEqual(response.status_code, 200)
            events = [json.loads(line) for line in response.streaming_content]

        self.assertEqual([event["event"] for event in events], ["delta", "delta", "result"])
        self.assertEqual(events[0]["data"], "시정 관측 ")
        final = events[-1]["data"]
        self.assertEqual(final["content"].strip(), "시정 관측 방법 [1]")
        self.assertEqual(final["evidence"][0]["url"], self.hit.entry.url)
        self.assertEqual(ChatMessage.objects.get(pk=final["id"]).content, final["content"])
