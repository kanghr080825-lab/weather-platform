from django.urls import path

from . import views

app_name = "operations"
urlpatterns = [
    path("impact/", views.impact_view, name="impact"),
    path("pirep/", views.pirep, name="pirep"),
    path("sun/", views.sun, name="sun"),
]
