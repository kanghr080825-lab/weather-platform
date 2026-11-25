from django.db import models
from django.utils import timezone

from core.models import Station


class GraphcastRun(models.Model):
    """공개 원천에서 받아 저장한 GraphCast 예보 한 회분(초기시각 기준)."""

    class Status(models.TextChoices):
        RUNNING = "running", "수신 중"
        READY = "ready", "준비됨"
        FAILED = "failed", "실패"

    init_time = models.DateTimeField("초기시각(UTC)", unique=True)
    source = models.CharField("원천 파일", max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    message = models.CharField(max_length=300, blank=True)
    grid = models.JSONField("격자 축", default=dict, blank=True)  # {"lat": [...], "lon": [...]}
    started_at = models.DateTimeField("수신 시작", default=timezone.now)
    finished_at = models.DateTimeField("수신 완료", null=True, blank=True)

    class Meta:
        ordering = ["-init_time"]
        verbose_name = verbose_name_plural = "GraphCast 회분"

    def __str__(self):
        return f"GraphCast {self.init_time:%Y-%m-%d %H}Z ({self.get_status_display()})"


class GraphcastStationSeries(models.Model):
    """지점별 예보 시계열. values 는 변수 키 -> [예보시각 수만큼의 값]."""

    run = models.ForeignKey(GraphcastRun, on_delete=models.CASCADE, related_name="series")
    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="graphcast_series")
    values = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "station"], name="uniq_graphcast_station_run")]
        verbose_name = verbose_name_plural = "GraphCast 지점 시계열"


class GraphcastField(models.Model):
    """영역 예보도 한 장(변수·예보시각). values 는 격자 행 우선(lat 축 × lon 축) 1차원 목록."""

    run = models.ForeignKey(GraphcastRun, on_delete=models.CASCADE, related_name="fields")
    var = models.CharField(max_length=12)
    lead_h = models.PositiveSmallIntegerField("예보시간(h)")
    values = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "var", "lead_h"], name="uniq_graphcast_field")]
        ordering = ["run", "var", "lead_h"]
        verbose_name = verbose_name_plural = "GraphCast 영역 예보도"
