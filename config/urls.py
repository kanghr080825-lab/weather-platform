import posixpath

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect
from django.urls import include, path, re_path
from django.views.static import serve
from knowledge.views import document_media

from core.middleware import demo_auto_login_enabled


@login_not_required
def login_view(request, *args, **kwargs):
    """시연 모드에서는 로그인 화면을 건너뛰고 첫 화면으로 보낸다 (자동 로그인)."""
    if demo_auto_login_enabled():
        return redirect("core:home")
    return auth_views.LoginView.as_view()(request, *args, **kwargs)


from config.weather_db import status as weather_db_status, observation_latest, forecast_latest

urlpatterns = [
    path('weather-db/status/', weather_db_status),
    path('weather-db/observations/', observation_latest),
    path('weather-db/predictions/', forecast_latest),
    path("admin/", admin.site.urls),
    path("accounts/login/", login_view, name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("core.urls")),
    path("obs/", include("observations.urls")),
    path("forecast/", include("forecasts.urls")),
    path("imagery/", include("imagery.urls")),
    path("ops/", include("operations.urls")),
    path("knowledge/", include("knowledge.urls")),
    path("assistant/", include("assistant.urls")),
    path("review/", include("review.urls")),
    path("climate/", include("climate.urls")),
    path("briefing/", include("briefing.urls")),
    path("graphcast/", include("graphcast.urls")),
]

def media(request, path):
    normalized = posixpath.normpath(path.replace("\\", "/")).lstrip("/")
    if normalized.startswith("docs/"):
        return document_media(request, normalized.removeprefix("docs/"))
    return serve(request, path, document_root=settings.MEDIA_ROOT)


if settings.SERVE_MEDIA:
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", media)]
