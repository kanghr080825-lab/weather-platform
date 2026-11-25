from django.urls import path

from . import views

app_name = "knowledge"
urlpatterns = [
    path("search/", views.search, name="search"),
    path("board/", views.board, name="board"),
    path("doc/<int:pk>/", views.detail, name="detail"),
    path("doc/<int:pk>/pdf/", views.pdf, name="pdf"),
]
