from django.urls import path

from . import views

app_name = "assistant"
urlpatterns = [
    path("", views.chat, name="chat"),
    path("api/ask", views.api_ask, name="api_ask"),
    path("api/chat", views.api_chat, name="api_chat"),   # 기상GPT 대화형 답변 (스트리밍)
    path("api/review/<int:pk>", views.request_review, name="request_review"),
    path("history/", views.history, name="history"),
    path("history/<int:pk>/", views.open_session, name="open_session"),
]
