"""일일 기상 브리핑 (5장) 데이터 모델.

- Schedule·Airspace·AirQuality·WeeklyOutlook: 플랫폼에서 즉시 조회하는 샘플 자료(시연용).
- BriefingDoc: 브리핑 한 건. 승인 흐름(초안→검토→승인→배포)은 review.Draft 를 그대로 쓴다.
"""
from django.db import models

from core.models import Station
from operations.models import MissionProfile
from review.models import Draft


class Schedule(models.Model):
    """임무 일정 (4쪽 '주요 임무 기상 영향 평가' 표의 한 행)."""

    date = models.DateField("날짜", db_index=True)
    start = models.TimeField("시작")
    end = models.TimeField("종료")
    base = models.ForeignKey(Station, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="기지")
    mission = models.ForeignKey(MissionProfile, null=True, blank=True, on_delete=models.SET_NULL,
                                verbose_name="판정 임무", help_text="비우면 '훈련비행' 기준")
    unit = models.CharField("대대", max_length=20, blank=True)
    subject = models.CharField("과목", max_length=40)
    airspace = models.CharField("공역", max_length=120, blank=True, help_text="공역 이름(지도 색칠에 쓰인다)")
    sort = models.IntegerField("순서", default=0)

    class Meta:
        ordering = ["date", "sort", "start"]
        verbose_name = verbose_name_plural = "임무 일정"

    def __str__(self):
        return f"{self.date} {self.start:%H%M}~{self.end:%H%M} {self.subject}"


class Airspace(models.Model):
    """공역 경계 (4쪽 지도). 좌표는 [[경도, 위도], …] 다각형."""

    name = models.CharField("공역명", max_length=40, unique=True)
    points = models.JSONField("경계 좌표")

    class Meta:
        ordering = ["name"]
        verbose_name = verbose_name_plural = "공역"

    def __str__(self):
        return self.name


class AirQuality(models.Model):
    """지역별 미세먼지 예보 등급 (3쪽)."""

    date = models.DateField("날짜", db_index=True)
    region = models.CharField("지역", max_length=20)
    pm10 = models.CharField("미세먼지 등급", max_length=10)
    pm25 = models.CharField("초미세먼지 등급", max_length=10)

    class Meta:
        ordering = ["date", "region"]
        unique_together = [("date", "region")]
        verbose_name = verbose_name_plural = "미세먼지 예보"

    def __str__(self):
        return f"{self.date} {self.region}"


class WeeklyOutlook(models.Model):
    """요일별 주간 예보 (5쪽)."""

    date = models.DateField("날짜", unique=True)
    sky = models.CharField("날씨", max_length=20)
    wind = models.CharField("바람", max_length=40)
    high = models.IntegerField("최고기온(℃)")
    low = models.IntegerField("최저기온(℃)")
    precip = models.CharField("강수", max_length=30, blank=True)

    class Meta:
        ordering = ["date"]
        verbose_name = verbose_name_plural = "주간 예보"

    def __str__(self):
        return f"{self.date} {self.sky}"


class BriefingDoc(models.Model):
    """일일 기상 브리핑 한 건 (하루 한 건). 칸 값은 DB 자동값 + 예보관 수정값(overrides)으로 이뤄진다."""

    draft = models.OneToOneField(Draft, on_delete=models.CASCADE, related_name="briefing_doc")
    date = models.DateField("브리핑 기준일", unique=True)
    overrides = models.JSONField("수정 값", default=dict, blank=True)  # {칸 키: 수정한 값}
    drawings = models.JSONField("그리기", default=dict, blank=True)    # {"쪽 번호": [그리기 개체, …]}
    cover_image = models.ImageField("배경 이미지", upload_to="briefing/%Y%m%d/", blank=True)
    cover_transform = models.JSONField("배경 위치·크기", default=dict, blank=True)  # {x, y, scale}
    snapshot = models.JSONField("검토 요청 시점 값", default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = verbose_name_plural = "일일 기상 브리핑"

    def __str__(self):
        return f"{self.date:%Y-%m-%d} 일일 기상 브리핑"

    @property
    def cover_url(self):
        return self.cover_image.url if self.cover_image else ""
