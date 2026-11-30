from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .indexer import index_document
from .models import Document, DocType, IndexEntry, REPOSITORY_PDF_SOURCE
from .search import BM25Store, Hit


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
