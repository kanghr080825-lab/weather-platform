from django.urls import path

from . import views

app_name = "imagery"
urlpatterns = [
    path("radar/", views.radar, name="radar"),
    path("satellite/", views.satellite, name="satellite"),
    path("satellite/report/", views.sat_report, name="sat_report"),   # 위성영상 분석 보고서(JSON)
]
