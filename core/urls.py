from django.urls import path

from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("api/map", views.api_map, name="api_map"),
    path("api/aoi", views.api_aoi, name="api_aoi"),
    path("todo/<str:name>/", views.placeholder, name="placeholder"),
    path("mode/<str:mode>/", views.set_mode, name="set_mode"),
    path("planned/<slug:slug>/", views.planned, name="planned"),
]
