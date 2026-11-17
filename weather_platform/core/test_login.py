"""로그인: 휴대폰 키보드가 아이디를 대문자로 바꾸거나 공백을 붙여도 로그인되어야 한다."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class LoginTests(TestCase):
    def setUp(self):
        self.url = reverse("login")
        User.objects.create_user("forecaster", password="Test-pass-123!")

    def login(self, username, password="Test-pass-123!"):
        return self.client.post(self.url, {"username": username, "password": password})

    def test_exact_lowercase_username_logs_in(self):
        self.assertEqual(self.login("forecaster").status_code, 302)

    def test_capitalized_or_spaced_username_logs_in(self):
        for name in ["Forecaster", "FORECASTER", "forecaster ", " Forecaster "]:
            self.client.logout()
            r = self.login(name)
            self.assertEqual(r.status_code, 302, name)
            self.assertEqual(int(self.client.session["_auth_user_id"]), User.objects.get(username="forecaster").pk)

    def test_wrong_password_or_unknown_user_still_fails(self):
        self.assertEqual(self.login("Forecaster", "wrong-password").status_code, 200)
        self.assertEqual(self.login("nobody").status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_same_spelling_with_different_case_prefers_exact_match(self):
        User.objects.create_user("Forecaster", password="Other-pass-456!")
        self.assertEqual(self.login("Forecaster", "Other-pass-456!").status_code, 302)  # 정확히 같은 철자의 계정
        self.client.logout()
        self.assertEqual(self.login("forecaster").status_code, 302)
        self.client.logout()
        self.assertEqual(self.login("FORECASTER").status_code, 200)  # 둘 중 어느 계정인지 알 수 없으면 거부

    def test_login_page_disables_phone_keyboard_autocorrect(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn('autocapitalize="none"', html)
        self.assertIn('autocorrect="off"', html)
