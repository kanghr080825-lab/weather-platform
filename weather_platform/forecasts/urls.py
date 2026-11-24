from django.urls import path

from . import views
# BEGIN: jeraldinekr-max lightning model routes
from . import lightning_views
# END: jeraldinekr-max lightning model routes

app_name = "forecasts"
urlpatterns = [
    # BEGIN: jeraldinekr-max lightning model routes
    path("lightning/", lightning_views.page, name="lightning"),
    path("lightning/frame/", lightning_views.frame, name="lightning_frame"),
    path("lightning/api/current", lightning_views.current, name="lightning_current"),
    path("lightning/api/current/<str:job_id>", lightning_views.progress, name="lightning_progress"),
    # END: jeraldinekr-max lightning model routes
    path("national/", views.national, name="national"),
    path("weekly/", views.weekly, name="weekly"),
    path("taf/", views.taf, name="taf"),
    path("taf/panel/<str:code>/", views.taf_panel, name="taf_panel"),
    path("map/", views.mapfc, name="mapfc"),
    path("warnings/", views.warnings, name="warnings"),
    path("nwp/", views.nwp, name="nwp"),
]
