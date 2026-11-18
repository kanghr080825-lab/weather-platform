from django.urls import path

from . import views

app_name = "forecasts"
urlpatterns = [
    path("national/", views.national, name="national"),
    path("weekly/", views.weekly, name="weekly"),
    path("taf/", views.taf, name="taf"),
    path("taf/panel/<str:code>/", views.taf_panel, name="taf_panel"),
    path("map/", views.mapfc, name="mapfc"),
    path("warnings/", views.warnings, name="warnings"),
    path("nwp/", views.nwp, name="nwp"),
]
