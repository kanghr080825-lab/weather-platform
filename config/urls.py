from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path
from django.views.static import serve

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

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif settings.SERVE_MEDIA:  # 시연 배포용 (로그인 사용자만 접근)
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})]
