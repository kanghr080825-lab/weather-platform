"""기상GPT 대화형 답변(assistant:api_chat) 테스트. 실제 AI 서버·인터넷은 부르지 않는다."""
import io
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from assistant.agents import chat as gpt
from assistant.models import ChatMessage
from knowledge import rag
from knowledge.indexer import index_document
from knowledge.models import Document, DocType, IndexEntry
from knowledge.search import Hit


def events(response):
    return [json.loads(line) for line in b"".join(response.streaming_content).decode().splitlines() if line.strip()]


class RouteTests(TestCase):
    def test_document_and_weather_questions_are_separated(self):
        self.assertEqual(gpt.route("지침상 시정 관측 방법은?"), "document")
        self.assertEqual(gpt.route("복사안개가 생기는 조건은?"), "document")
        self.assertEqual(gpt.route("지금 전 기지 실황 알려줘"), "weather")

    def test_short_follow_up_reuses_previous_question_for_search(self):
        history = [{"role": "user", "content": "시정 관측 방법은?"}, {"role": "assistant", "content": "…"}]
        self.assertEqual(gpt._retrieval_query("야간에는?", history), "시정 관측 방법은? 야간에는?")


class StreamParseTests(SimpleTestCase):
    @patch.dict(os.environ, {"KNOWLEDGE_AI_PROVIDER": "cloudflare", "CLOUDFLARE_ACCOUNT_ID": "a",
                             "CLOUDFLARE_API_TOKEN": "t"}, clear=True)
    def test_cloudflare_sse_chunks_are_yielded_in_order(self):
        body = (b'data: {"choices":[{"delta":{"content":"\xec\x8b\x9c\xec\xa0\x95"}}]}\n\n'
                b'data: {"choices":[{"delta":{"content":" [1]"}}]}\n\ndata: [DONE]\n\n')
        hit = Hit(SimpleNamespace(title="지침", text="시정은 목측한다."), 1)
        with patch("knowledge.rag._open", return_value=io.BytesIO(body)) as opened:
            self.assertEqual("".join(rag.answer_stream("시정?", [hit], [{"role": "user", "content": "앞 질문"}])), "시정 [1]")
        payload = opened.call_args[0][1]
        self.assertTrue(payload["stream"])
        self.assertEqual([m["role"] for m in payload["messages"]], ["system", "user", "user"])


    @patch.dict(os.environ, {"KNOWLEDGE_AI_PROVIDER": "ollama", "KNOWLEDGE_OLLAMA_URL": "https://llm.example.test",
                             "KNOWLEDGE_OLLAMA_TOKEN": "t", "KNOWLEDGE_CHAT_MODEL": "qwen2.5:3b"}, clear=True)
    def test_team_gateway_non_streamed_reply_still_works(self):
        # scripts/ollama_tunnel_gateway.py 는 stream:false 로 바꿔 한 번에 JSON 하나를 돌려준다
        body = '{"model":"qwen2.5:3b","message":{"role":"assistant","content":"목측합니다 [1]"},"done":true}\n'.encode()
        hit = Hit(SimpleNamespace(title="지침", text="시정은 목측한다."), 1)
        with patch("knowledge.rag._open", return_value=io.BytesIO(body)) as opened:
            self.assertEqual("".join(rag.answer_stream("시정?", [hit])), "목측합니다 [1]")
        url, payload, token = opened.call_args[0]
        self.assertEqual((url, payload["model"], token), ("https://llm.example.test/api/chat", "qwen2.5:3b", "t"))


class ChatApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("gpt", password="x")
        self.client.force_login(self.user)
        doc = Document.objects.create(title="시정 관측 지침", body="시정은 목측으로 관측하며 검은 물체를 기준으로 삼는다.",
                                      classification=0, doc_type=DocType.REGULATION, published_at=timezone.now())
        index_document(doc)
        self.entry = IndexEntry.objects.get(source_id=doc.pk)

    def post(self, question, history=None):
        return self.client.post(reverse("assistant:api_chat"), json.dumps({"question": question, "history": history or []}),
                                content_type="application/json")

    def test_document_answer_streams_and_is_saved(self):
        with patch("knowledge.rag.enabled", return_value=True), \
                patch("knowledge.rag.search", return_value=[Hit(self.entry, 1.0)]), \
                patch("knowledge.rag.answer_stream", return_value=iter(["시정은 ", "목측합니다 [1]"])):
            evs = events(self.post("지침상 시정 관측 방법은?"))
        kinds = [e["t"] for e in evs]
        self.assertEqual(kinds[0], "route")
        self.assertEqual(evs[0]["route"], "document")
        self.assertIn("sources", kinds)
        self.assertEqual("".join(e["text"] for e in evs if e["t"] == "delta"), "시정은 목측합니다 [1]")
        done = evs[-1]
        self.assertEqual(done["t"], "done")
        msg = ChatMessage.objects.get(pk=done["id"])
        self.assertEqual((msg.content, msg.backend, len(msg.evidence)), ("시정은 목측합니다 [1]", "AI 문서 답변", 1))

    def test_without_ai_server_document_passages_are_shown(self):
        with patch("knowledge.rag.enabled", return_value=False):
            evs = events(self.post("지침상 시정 관측 방법은?"))
        text = "".join(e["text"] for e in evs if e["t"] == "delta")
        self.assertIn("AI 답변 서버가 연결되어 있지 않아", text)
        self.assertIn("시정 관측 지침", text)
        self.assertEqual(evs[-1]["t"], "done")

    def test_weather_question_returns_the_orchestrator_message(self):
        evs = events(self.post("지금 전 기지 실황 알려줘"))
        self.assertEqual(evs[0]["route"], "weather")
        message = next(e for e in evs if e["t"] == "message")["message"]
        self.assertIn("content", message)
        self.assertEqual(evs[-1]["t"], "done")

    def test_empty_question_is_rejected(self):
        self.assertEqual(self.post("  ").status_code, 400)
