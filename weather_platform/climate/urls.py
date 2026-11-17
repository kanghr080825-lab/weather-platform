from django.urls import path

from . import views

app_name = "climate"
urlpatterns = [
    path("outlook/", views.outlook, name="outlook"),
    path("outlook/upload/", views.outlook_upload, name="outlook_upload"),
    path("outlook/<int:pk>/delete/", views.outlook_delete, name="outlook_delete"),
]
