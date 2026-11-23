from django.urls import path

from . import views

app_name = "observations"
urlpatterns = [
    path("af/", views.current_af, name="current_af"),
    path("civil/", views.current_civil, name="current_civil"),
    path("kma/", views.current_kma, name="current_kma"),
    path("station/<str:code>/", views.station_detail, name="station"),
    path("amos/", views.amos, name="amos"),
    *[path(f"amos/{slug}/", views.amos_base, {"slug": slug}, name=f"amos_{slug}") for slug, _ in views.AMOS_BASES],
    path("api/latest", views.api_latest, name="api_latest"),
]
