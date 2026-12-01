from django.urls import path

from . import views

app_name = "graphcast"

urlpatterns = [
    path("", views.index, name="index"),
    path("field/", views.field, name="field"),
    path("interp/", views.interp, name="interp"),   # 예보 해석 보고서(JSON)
]
