from django.conf import settings
from django.db import models


class ChatSession(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_sessions")
    created_at = models.DateTimeField(auto_now_add=True)
    title = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = verbose_name_plural = "대화 세션"

    def __str__(self):
        return self.title or f"대화 {self.pk}"


class ChatMessage(models.Model):
    """질의·답변·근거·수행단계를 모두 남겨 사후 검증이 가능하게 한다 (설계서 8.3)."""

    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=[("user", "사용자"), ("assistant", "AI")])
    content = models.TextField()
    intents = models.JSONField(default=list, blank=True)
    evidence = models.JSONField(default=list, blank=True)
    trace = models.JSONField(default=list, blank=True)
    tables = models.JSONField(default=list, blank=True)
    confidence = models.CharField(max_length=8, blank=True)
    backend = models.CharField(max_length=30, blank=True)
    map_link = models.CharField(max_length=300, blank=True)
    elapsed_ms = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = verbose_name_plural = "대화 메시지"

    def __str__(self):
        return f"{self.get_role_display()}: {self.content[:40]}"

    def as_dict(self):
        return {
            "id": self.pk, "role": self.role, "content": self.content, "intents": self.intents,
            "evidence": self.evidence, "trace": self.trace, "tables": self.tables, "confidence": self.confidence,
            "backend": self.backend, "map_link": self.map_link, "elapsed_ms": self.elapsed_ms,
        }
