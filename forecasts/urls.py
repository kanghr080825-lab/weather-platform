from django.urls import path

from . import views

app_name = "forecasts"
urlpatterns = [
    path("national/", views.national, name="national"),
    path("weekly/", views.weekly, name="weekly"),
    path("taf/", views.taf, name="taf"),
    path("warnings/", views.warnings, name="warnings"),
    path("nwp/", views.nwp, name="nwp"),
    path("lightning/", views.lightning, name="lightning"),
    path("lightning/frame/", views.lightning_frame, name="lightning_frame"),
]
