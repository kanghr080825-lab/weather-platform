from django.urls import path

from . import views

app_name = "imagery"
urlpatterns = [
    path("radar/", views.radar, name="radar"),
    path("radar/frame/<int:ts>.png", views.radar_frame, name="radar_frame"),   # 인터넷 레이더 프레임(PNG)
    path("radar/report/", views.radar_report, name="radar_report"),            # 레이다영상 분석 보고서(JSON)
    path("satellite/", views.satellite, name="satellite"),
    path("satellite/frame/<int:ts>.png", views.sat_frame, name="sat_frame"),   # 흑백 적외 프레임(PNG)
    path("satellite/report/", views.sat_report, name="sat_report"),   # 위성영상 분석 보고서(JSON)
]
