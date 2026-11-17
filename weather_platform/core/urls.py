from django.urls import path

from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("api/map", views.api_map, name="api_map"),
    path("api/aoi", views.api_aoi, name="api_aoi"),
    path("api/station/<str:code>", views.api_station, name="api_station"),
    path("space/forecast/", views.space_forecast, name="space_forecast"),
    path("todo/<str:name>/", views.placeholder, name="placeholder"),
]
