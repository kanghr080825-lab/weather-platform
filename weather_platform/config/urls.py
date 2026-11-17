from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from core.forms import LoginForm

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(authentication_form=LoginForm), name="login"),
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
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    # 운영(Render): 영상·업로드 파일은 별도 파일서버가 없으므로 Django 가 직접 내준다.
    # LoginRequiredMiddleware 때문에 로그인한 사용자에게만 제공된다(시연 규모용 구성).
    from django.urls import re_path
    from django.views.static import serve
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})]
