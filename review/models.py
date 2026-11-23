from django.conf import settings
from django.db import models


class DraftKind(models.TextChoices):
    BRIEFING = "briefing", "정시 기상 브리핑"
    DAILY = "daily", "일일 기상보고"
    WARNING_SUMMARY = "warning", "특보 영향 요약"
    ANSWER = "answer", "AI 질의 답변"


class Status(models.TextChoices):
    DRAFT = "draft", "AI 초안"
    IN_REVIEW = "in_review", "검토 요청"
    APPROVED = "approved", "승인"
    REJECTED = "rejected", "반려"
    PUBLISHED = "published", "배포"


class Confidence(models.TextChoices):
    HIGH = "high", "높음"
    MEDIUM = "medium", "보통"
    LOW = "low", "낮음"


class Draft(models.Model):
    """AI 생성 산출물. 예보관 승인 후에만 공식 배포된다 (설계서 8.1)."""

    kind = models.CharField("종류", max_length=10, choices=DraftKind.choices)
    title = models.CharField("제목", max_length=200)
    body = models.TextField("본문")
    evidence = models.JSONField("근거", default=list, blank=True)
    confidence = models.CharField("신뢰도", max_length=8, choices=Confidence.choices, default=Confidence.MEDIUM)
    status = models.CharField("상태", max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    version = models.IntegerField("버전", default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="drafts_created")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="drafts_reviewed", verbose_name="검토자")
    review_comment = models.TextField("검토 의견/반려 사유", blank=True)
    approved_at = models.DateTimeField("승인시각", null=True, blank=True)
    published_at = models.DateTimeField("배포시각", null=True, blank=True)
    source_message = models.ForeignKey("assistant.ChatMessage", null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = verbose_name_plural = "검토 대상 산출물"

    def __str__(self):
        return f"[{self.get_status_display()}] {self.title} v{self.version}"


class DraftRevision(models.Model):
    """예보관 수정 이력 — 평가 데이터·모델 개선에 활용 (설계서 8.1 ④ 피드백 축적)."""

    draft = models.ForeignKey(Draft, on_delete=models.CASCADE, related_name="revisions")
    version = models.IntegerField()
    body = models.TextField()
    edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=20)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
