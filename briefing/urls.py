from django.urls import path

from . import views

app_name = "briefing"
urlpatterns = [
    path("", views.list_view, name="list"),
    path("new/", views.create, name="create"),
    path("<int:pk>/", views.editor, name="editor"),
    path("<int:pk>/field/", views.field, name="field"),
    path("<int:pk>/field/reset/", views.field_reset, name="field_reset"),
    path("<int:pk>/drawing/<int:page>/", views.drawing, name="drawing"),
    path("<int:pk>/cover/", views.cover_upload, name="cover"),
    path("<int:pk>/cover/transform/", views.cover_transform, name="cover_transform"),
    path("<int:pk>/cover/reset/", views.cover_reset, name="cover_reset"),
    path("<int:pk>/action/", views.action, name="action"),
]
