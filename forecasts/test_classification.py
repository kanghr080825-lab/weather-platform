from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, override_settings
from django.utils import timezone

from assistant.agents.specialists import ForecastAgent
from core.models import Classification, Role, Station, UserProfile
from observations.models import Observation
from operations.models import MissionProfile

from .models import Forecast, ForecastKind, ForecastPoint, visible_forecasts


@override_settings(DEMO_AUTO_LOGIN=False)
class ForecastClassificationTests(TestCase):
    """예보문은 사용자의 취급 등급까지만 보여야 한다."""

    def setUp(self):
        self.station = Station.objects.create(code="K-59", icao="RKTU", name="청주", lat=36.7, lon=127.5)
        MissionProfile.objects.create(name="훈련비행")
        now = timezone.now()
        ForecastPoint.objects.create(station=self.station, issue_time=now, valid_time=now, temperature_c=1)
        Observation.objects.create(station=self.station, obs_time=now, temperature_c=1)
        for kind in (ForecastKind.NATIONAL, ForecastKind.WEEKLY, ForecastKind.TAF):
            for age, level in ((2, Classification.PUBLIC), (1, Classification.RESTRICTED), (0, Classification.SECRET)):
                Forecast.objects.create(
                    kind=kind, station=self.station if kind == ForecastKind.TAF else None, classification=level,
                    title=f"제목등급{level.value}", text=f"본문등급{level.value}", issue_time=now - timedelta(hours=age),
                    valid_from=now, valid_to=now + timedelta(days=1))
        self.user = get_user_model().objects.create_user("u", password="Throwaway-9182-x")
        self.profile = UserProfile.objects.create(user=self.user, role=Role.FORECASTER)

    def login(self, level):
        self.profile.clearance = level
        self.profile.save()
        self.client.force_login(self.user)

    def test_pages_hide_higher_classifications(self):
        for level in Classification.values:
            self.login(level)
            for url in ("/forecast/national/", "/forecast/weekly/", "/forecast/taf/", "/obs/base/K-59/"):
                with self.subTest(level=level, url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    for hidden in range(level + 1, 3):
                        self.assertNotContains(response, f"본문등급{hidden}")
                        self.assertNotContains(response, f"제목등급{hidden}")
                    self.assertContains(response, f"등급{level}")

    def test_assistant_uses_the_newest_permitted_taf(self):
        for level in Classification.values:
            self.login(level)
            user = get_user_model().objects.get(pk=self.user.pk)
            now = timezone.now()
            query = type("Q", (), {"stations": [self.station], "start": now - timedelta(hours=1),
                                   "end": now + timedelta(hours=1), "time_label": "지금"})()
            details = " ".join(ForecastAgent().run(query, {"user": user, "clearance": level}).details)
            self.assertIn(f"본문등급{level}", details)

    def test_anonymous_sees_public_only(self):
        self.assertEqual(set(visible_forecasts(AnonymousUser()).values_list("classification", flat=True)), {0})
