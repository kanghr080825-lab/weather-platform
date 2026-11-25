import posixpath

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path
from django.views.static import serve
from knowledge.views import document_media

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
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
