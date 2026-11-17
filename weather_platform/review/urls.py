from django.urls import path

from . import views

app_name = "review"
urlpatterns = [
    path("", views.draft_list, name="list"),
    path("<int:pk>/", views.draft_detail, name="detail"),
    path("<int:pk>/action/", views.draft_action, name="action"),
    path("briefing/", views.generate_briefing, name="briefing"),
]
