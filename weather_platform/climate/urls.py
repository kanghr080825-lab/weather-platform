from django.urls import path

from . import analysis_views, views

app_name = "climate"
urlpatterns = [
    path("analysis/", analysis_views.analysis, name="analysis"),
    path("analysis/api/", analysis_views.api_analysis, name="api_analysis"),
    path("analysis/api/series/", analysis_views.api_analysis_series, name="api_analysis_series"),
    path("outlook/", views.outlook, name="outlook"),
    path("outlook/upload/", views.outlook_upload, name="outlook_upload"),
    path("outlook/<int:pk>/delete/", views.outlook_delete, name="outlook_delete"),
]
