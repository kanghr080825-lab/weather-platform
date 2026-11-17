from django.contrib import admin

from .models import ChatMessage, ChatSession


class MessageInline(admin.StackedInline):
    model = ChatMessage
    extra = 0
    readonly_fields = ("role", "content", "intents", "confidence", "backend", "evidence", "trace", "created_at")


@admin.register(ChatSession)
class ChatSessionAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "created_at")
    inlines = [MessageInline]
