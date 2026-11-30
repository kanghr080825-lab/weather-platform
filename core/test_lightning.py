# BEGIN: jeraldinekr-max lightning homepage integration tests
import pathlib
import re
import threading
from types import SimpleNamespace
from unittest.mock import patch
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse


class LightningPageTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('lightning-test', password='Test-only-pass-123!')
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        self.bridge = SimpleNamespace(HERE=pathlib.Path(settings.BASE_DIR)/'experiments'/'prediction-ui', LOCK=threading.Lock(), JOBS={}, execute=lambda job: None)

    @override_settings(DEMO_AUTO_LOGIN=False)
    def test_login_required(self):
        self.client.logout()
        response = self.client.get(reverse('core:planned', args=['lightning']))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_existing_menu_is_not_duplicated_and_other_planned_pages_stay_intact(self):
        from .context_processors import MODES
        links = [item for mode in MODES.values() for _, _, items in mode['menu'] for item in items]
        lightning = [link for link in links if link[0] == '낙뢰예측모델']
        self.assertEqual(lightning, [('낙뢰예측모델', 'forecasts:lightning', ())])
        response = self.client.get(reverse('core:planned', args=['airlift']))
        self.assertContains(response, '화면 준비 중')

    def test_homepage_menu_without_iframe(self):
        response = self.client.get(reverse('core:planned', args=['lightning']))
        self.assertContains(response, '낙뢰예측모델')
        self.assertNotContains(response, '<iframe')
        self.assertContains(response, 'name="current-csrf"')
        self.assertContains(response, '실시간 업데이트')
        with patch('core.lightning_views.bridge', return_value=self.bridge):
            response = self.client.get(reverse('core:lightning_frame'))
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        self.assertContains(response, '실시간 업데이트')
        self.assertContains(response, 'name="current-csrf"')

    def test_csrf_and_existing_job_reuse(self):
        url = reverse('core:lightning_current')
        self.assertEqual(self.client.post(url, data='{}', content_type='application/json').status_code, 403)
        with patch('core.lightning_views.bridge', return_value=self.bridge):
            frame = self.client.get(reverse('core:lightning_frame'))
            token = re.search(r'name="current-csrf" content="([^"]+)"', frame.content.decode())[1]
            self.bridge.JOBS['running-id'] = {'id': 'running-id', 'status': 'running'}
            response = self.client.post(url, data='{}', content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()['id'], 'running-id')
# END: jeraldinekr-max lightning homepage integration tests
