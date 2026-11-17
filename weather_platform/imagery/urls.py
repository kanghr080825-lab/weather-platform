from django.urls import path

from . import surface, views

app_name = "imagery"
urlpatterns = [
    path("radar/", views.radar, name="radar"),
    path("surface/", surface.surface, name="surface"),
    path("surface/img/<str:stamp>.png", surface.surface_image, name="surface_image"),
    path("satellite/", views.satellite, name="satellite"),
    path("satellite/frame/<str:sat>/<str:area>/<str:product>/<str:stamp>.jpg", views.satellite_frame,
         name="satellite_frame"),
    path("satellite/received/<str:area>/<str:product>/<str:stamp>.jpg", views.satellite_received,
         name="satellite_received"),
]
