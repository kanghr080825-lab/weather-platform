from django.urls import path

from . import views

app_name = "imagery"
urlpatterns = [
    path("radar/", views.radar, name="radar"),
    path("satellite/", views.satellite, name="satellite"),
]
