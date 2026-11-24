from django.urls import path

from imagery import analog

from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("api/map", views.api_map, name="api_map"),
    path("api/aoi", views.api_aoi, name="api_aoi"),
    path("todo/<str:name>/", views.placeholder, name="placeholder"),
    path("mode/<str:mode>/", views.set_mode, name="set_mode"),
    path("planned/analog-chart/", analog.page, name="analog_chart"),
    path("planned/analog-chart/image/<str:stamp>/", analog.image, name="analog_chart_image"),
    path("planned/<slug:slug>/", views.planned, name="planned"),
]
