from django.urls import path

from . import airbase, views

app_name = "climate"
urlpatterns = [
    path("conditional/", views.conditional, name="conditional"),
    path("temperature/", views.temperature, name="temperature"),
    path("precipitation/", views.precipitation, name="precipitation"),
    path("multi/", views.multi, name="multi"),
    path("airbase/", airbase.airbase, name="airbase"),
]
