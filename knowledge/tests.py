import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import rag
from .indexer import index_document
from .models import Document, DocType, IndexEntry, REPOSITORY_PDF_SOURCE
from .search import BM25Store, Hit


class OllamaAccessTests(SimpleTestCase):
    @patch.dict(os.environ, {"KNOWLEDGE_OLLAMA_URL": "https://ollama.example.test"}, clear=True)
    def test_remote_ollama_requires_bearer_token(self):
        with patch("knowledge.rag._request") as request:
            with self.assertRaises(ValueError):
                rag._ollama("/api/embed", {"input": "test"})
            request.assert_not_called()
            with patch.dict(os.environ, {"KNOWLEDGE_OLLAMA_TOKEN": "test-token"}):
                rag._ollama("/api/embed", {"input": "test"})
            request.assert_called_once_with(
                "https://ollama.example.test/api/embed", {"input": "test"}, "test-token",
            )

    @patch.dict(os.environ, {
        "KNOWLEDGE_OLLAMA_URL": "https://ollama.example.test",
        "KNOWLEDGE_OLLAMA_ACCESS_CLIENT_ID": "test-id",
        "KNOWLEDGE_OLLAMA_ACCESS_CLIENT_SECRET": "test-secret",
    }, clear=True)
    def test_access_credentials_are_sent_only_to_https_endpoint(self):
        with patch("knowledge.rag._request") as request:
            rag._ollama("/api/embed", {"input": "test"})
            request.assert_called_once_with(
                "https://ollama.example.test/api/embed", {"input": "test"}, None,
                access_headers={"CF-Access-Client-Id": "test-id", "CF-Access-Client-Secret": "test-secret"},
            )
            with patch.dict(os.environ, {"KNOWLEDGE_OLLAMA_URL": "http://ollama.example.test"}):
                with self.assertRaises(ValueError):
                    rag._ollama("/api/embed", {"input": "test"})
            self.assertEqual(request.call_count, 1)

    @patch.dict(os.environ, {"KNOWLEDGE_AI_PROVIDER": "ollama"}, clear=True)
    def test_ollama_removes_citation_numbers_outside_the_supplied_passages(self):
        from types import SimpleNamespace

        hit = Hit(SimpleNamespace(title="판독 지침", text="100m 단위로 관측합니다."), 1)
        with patch("knowledge.rag._ollama", return_value={"message": {"content": "100m [1] [4]"}}):
            self.assertEqual(rag.answer("관측 단위는?", [hit]), "100m [1]")


@override_settings(DEMO_AUTO_LOGIN=True, DEMO_AUTO_LOGIN_USER="demo-reader")
class RepositoryPDFLoginTests(TestCase):
    def test_demo_session_can_search_without_an_extra_login(self):
        get_user_model().objects.create_user("demo-reader", password="test-password")
        doc = Document.objects.create(
            title="복사안개 PDF", body="복사안개 검색 본문", source=REPOSITORY_PDF_SOURCE,
            classification=0, doc_type=DocType.REGULATION, published_at=timezone.now(),
        )
        index_document(doc)
        entry = IndexEntry.objects.get(source_id=doc.pk)
        search = reverse("knowledge:search")
        detail = reverse("knowledge:detail", args=[doc.pk])
        self.assertEqual(BM25Store().search("복사안개"), [])
        with patch("knowledge.rag.enabled", return_value=True), patch(
            "knowledge.rag.search", return_value=[Hit(entry, 1.0)],
        ) as retrieve, patch("knowledge.rag.answer", return_value="검증 응답"):
            response = self.client.get(search, {"q": "복사안개", "ai": "1"})
            self.assertContains(response, doc.title)
            self.assertContains(response, "검증 응답")
            retrieve.assert_called_once()
            self.assertEqual(self.client.get(detail).status_code, 200)

    def test_combined_search_shows_keyword_results_and_starts_the_assistant(self):
        get_user_model().objects.create_user("demo-reader")
        doc = Document.objects.create(
            title="복사안개 PDF", body="복사안개 검색 본문", source=REPOSITORY_PDF_SOURCE,
            classification=0, doc_type=DocType.REGULATION, published_at=timezone.now(),
        )
        index_document(doc)
        search = reverse("knowledge:search")
        response = self.client.get(search, {"q": "복사안개", "ask": "1"})

        self.assertContains(response, doc.title)
        self.assertContains(response, "관련 자료 1건")
        self.assertContains(response, "data-knowledge-result")
        self.assertContains(response, reverse("assistant:api_ask"))
        self.assertNotContains(self.client.get(search, {"q": "복사안개"}), 'id="chatLog"')

    def test_related_materials_show_five_before_the_expander(self):
        get_user_model().objects.create_user("demo-reader")
        for number in range(1, 7):
            doc = Document.objects.create(
                title=f"복사안개 테스트 문서 {number}", body="복사안개 검색 본문",
                source=REPOSITORY_PDF_SOURCE, classification=0,
                doc_type=DocType.REGULATION, published_at=timezone.now(),
            )
            index_document(doc)
        response = self.client.get(reverse("knowledge:search"), {"q": "복사안개", "ask": "1"})
        self.assertContains(response, "관련 자료 6건")
        first, remaining = response.content.decode().split("<summary>나머지 자료 1건 보기</summary>")
        self.assertEqual(first.count("복사안개 테스트 문서"), 5)
        self.assertEqual(remaining.count("복사안개 테스트 문서"), 1)
        self.assertTrue(first.rstrip().endswith("<details>"))
