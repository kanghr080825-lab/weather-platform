from django.urls import path

from . import views

app_name = "graphcast"

urlpatterns = [
    path("", views.index, name="index"),
    path("field/", views.field, name="field"),
]
