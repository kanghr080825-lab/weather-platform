from django.conf import settings
from django.db import models


class ConvertStatus(models.TextChoices):
    READY = "ready", "슬라이드 변환 완료"
    PDF_ONLY = "pdf", "PDF만 제공"
    FAILED = "failed", "변환 실패"


def _upload_to(instance, filename):
    return f"outlook/{instance.issued:%Y%m}/{filename}"


class Outlook(models.Model):
    """기상전망 자료: 담당자가 작성한 PPT 를 올리면 슬라이드 이미지·PDF 로 변환해 웹에 표출한다."""

    title = models.CharField("제목", max_length=100, help_text="예: '26년 11월 기상 전망")
    period = models.CharField("전망 대상 기간", max_length=40, help_text="예: 2026년 11월")
    issued = models.DateField("작성일")
    author = models.CharField("담당자", max_length=60, blank=True, help_text="예: 기후정보실 기후예측담당")
    contact = models.CharField("연락처", max_length=40, blank=True)
    pptx = models.FileField("PPT 원본", upload_to=_upload_to)
    pdf = models.FileField("PDF", upload_to=_upload_to, blank=True)
    status = models.CharField("변환 상태", max_length=10, choices=ConvertStatus.choices, default=ConvertStatus.FAILED)
    convert_log = models.TextField("변환 기록", blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="올린 사람", null=True, blank=True,
                                    on_delete=models.SET_NULL)
    created = models.DateTimeField("탑재 시각", auto_now_add=True)

    class Meta:
        ordering = ["-issued", "-created"]
        verbose_name = verbose_name_plural = "기상전망 자료"

    def __str__(self):
        return f"{self.title} ({self.issued:%Y-%m-%d})"


class Slide(models.Model):
    outlook = models.ForeignKey(Outlook, on_delete=models.CASCADE, related_name="slides")
    number = models.PositiveIntegerField("쪽")
    image = models.ImageField("슬라이드 이미지", upload_to="outlook/slides/")
    title = models.CharField("슬라이드 제목", max_length=200, blank=True)

    class Meta:
        ordering = ["number"]
        unique_together = [("outlook", "number")]

    def __str__(self):
        return f"{self.outlook_id}-{self.number}"
