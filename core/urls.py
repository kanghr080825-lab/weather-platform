from django.urls import path

from imagery import analog

from . import views
# BEGIN: jeraldinekr-max existing lightning page endpoints
from . import lightning_views
# END: jeraldinekr-max existing lightning page endpoints

app_name = "core"
urlpatterns = [
    path("api/weather-alerts", lightning_views.home_alerts, name="weather_alerts"),
    path("forecast/lightning/", lightning_views.page, name="lightning_forecast"),
    path("planned/lightning/api/history/<str:date>", lightning_views.historical, name="lightning_historical"),
    # BEGIN: jeraldinekr-max existing lightning page endpoints
    path("planned/lightning/frame/", lightning_views.frame, name="lightning_frame"),
    path("planned/lightning/api/current", lightning_views.current, name="lightning_current"),
    path("planned/lightning/api/latest", lightning_views.latest, name="lightning_latest"),
    path("planned/lightning/api/current/<str:job_id>", lightning_views.progress, name="lightning_progress"),
    # END: jeraldinekr-max existing lightning page endpoints
    path("", views.home, name="home"),
    path("api/map", views.api_map, name="api_map"),
    path("api/aoi", views.api_aoi, name="api_aoi"),
    path("api/feedback", views.api_feedback, name="api_feedback"),  # AI 해석 평가(좋아요·나빠요)
    path("api/live", views.api_live, name="api_live"),            # 지점 인터넷 관측·3일 예보
    path("api/overlays", views.api_overlays, name="api_overlays"),  # 인터넷 레이더·위성 영상 정보
    path("api/demo-radar.png", views.demo_radar, name="demo_radar"),  # 시연용 가상 집중호우 레이더 영상
    path("todo/<str:name>/", views.placeholder, name="placeholder"),
    path("mode/<str:mode>/", views.set_mode, name="set_mode"),
    path("planned/analog-chart/", analog.page, name="analog_chart"),
    path("planned/analog-chart/image/<str:stamp>/", analog.image, name="analog_chart_image"),
    path("planned/<slug:slug>/", views.planned, name="planned"),
]
