"""AI 해석 평가(좋아요·나빠요) API 테스트."""
import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import AIFeedback


class FeedbackApiTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("forecaster-a", password="x")
        self.b = User.objects.create_user("forecaster-b", password="x")

    def post(self, user, rating, ref="sat:2026-11-17T04:30:00Z"):
        self.client.force_login(user)
        return self.client.post(reverse("core:api_feedback"), json.dumps(
            {"kind": "sat_report", "ref": ref, "rating": rating, "summary": "흐림 94%"}), content_type="application/json")

    def test_vote_change_and_cancel(self):
        r = self.post(self.a, 1).json()
        self.assertEqual((r["mine"], r["up"], r["down"]), (1, 1, 0))
        r = self.post(self.b, -1).json()
        self.assertEqual((r["mine"], r["up"], r["down"]), (-1, 1, 1))
        r = self.post(self.a, -1).json()                     # 바꾸기 → 사용자당 하나만 남는다
        self.assertEqual((r["up"], r["down"]), (0, 2))
        self.assertEqual(AIFeedback.objects.get(user=self.a).summary, "흐림 94%")
        r = self.post(self.a, 0).json()                      # 다시 누르면 취소
        self.assertEqual((r["mine"], r["down"]), (0, 1))

    def test_get_state_and_validation(self):
        self.post(self.a, 1)
        r = self.client.get(reverse("core:api_feedback"), {"kind": "sat_report", "ref": "sat:2026-11-17T04:30:00Z"}).json()
        self.assertEqual((r["mine"], r["up"]), (1, 1))
        self.assertEqual(self.client.get(reverse("core:api_feedback"), {"kind": "bogus", "ref": "x"}).status_code, 400)
        self.assertEqual(self.post(self.a, 5).status_code, 400)

    def test_pages_carry_feedback_hooks(self):
        self.client.force_login(self.a)
        html = self.client.get(reverse("core:home")).content.decode()
        self.assertIn('name="wx-feedback-url"', html)
        self.assertIn("js/feedback.js", html)
