from django.db import models

from core.models import Classification, Station


class ForecastKind(models.TextChoices):
    NATIONAL = "NATIONAL", "전국 오늘·내일 예보"
    WEEKLY = "WEEKLY", "전국 주간예보"
    TAF = "TAF", "기지 예보(TAF)"
    BRIEF = "BRIEF", "작전기상 브리핑"


class Forecast(models.Model):
    """예보문(텍스트). RDB + Vector DB 색인 대상 (설계서 4.1)."""

    kind = models.CharField("종류", max_length=10, choices=ForecastKind.choices)
    station = models.ForeignKey(Station, null=True, blank=True, on_delete=models.CASCADE, verbose_name="지점")
    title = models.CharField("제목", max_length=200)
    issue_time = models.DateTimeField("발표시각", db_index=True)
    valid_from = models.DateTimeField("유효 시작")
    valid_to = models.DateTimeField("유효 종료")
    text = models.TextField("예보문")
    issued_by = models.CharField("발표기관", max_length=50, default="공군기상단")
    classification = models.IntegerField("보안등급", choices=Classification.choices, default=Classification.PUBLIC)

    class Meta:
        ordering = ["-issue_time"]
        verbose_name = verbose_name_plural = "예보문"

    def __str__(self):
        return self.title


def visible_forecasts(user):
    """사용자 취급 등급 이하의 예보문만 (프로필이 없으면 평문만)."""
    from core.utils import get_profile

    profile = get_profile(user)
    return Forecast.objects.filter(classification__lte=profile.clearance if profile else Classification.PUBLIC)


class ForecastPoint(models.Model):
    """수치예보 지점 시계열(격자에서 추출한 값). 에이전트가 도구로 정확히 조회한다 (설계서 3.1, 5.3)."""

    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="forecast_points")
    model = models.CharField("모델", max_length=20, default="KIM")
    issue_time = models.DateTimeField("모델 기준시각(UTC)", db_index=True)
    valid_time = models.DateTimeField("예보 시각(UTC)", db_index=True)
    wind_dir = models.IntegerField("풍향(°)", null=True, blank=True)
    wind_speed_kt = models.FloatField("풍속(kt)", null=True, blank=True)
    gust_kt = models.FloatField("돌풍(kt)", null=True, blank=True)
    visibility_m = models.FloatField("시정(m)", null=True, blank=True)
    ceiling_ft = models.FloatField("운고(ft)", null=True, blank=True)
    precip_mm = models.FloatField("강수량(mm/h)", null=True, blank=True)
    temperature_c = models.FloatField("기온(℃)", null=True, blank=True)
    pop = models.IntegerField("강수확률(%)", null=True, blank=True)
    sky = models.CharField("하늘상태", max_length=20, blank=True)

    class Meta:
        ordering = ["valid_time"]
        unique_together = [("station", "model", "issue_time", "valid_time")]
        verbose_name = verbose_name_plural = "수치예보 지점값"

    def as_values(self):
        return {
            "wind_dir": self.wind_dir, "wind_speed_kt": self.wind_speed_kt, "gust_kt": self.gust_kt,
            "visibility_m": self.visibility_m, "ceiling_ft": self.ceiling_ft, "precip_mm": self.precip_mm,
            "temperature_c": self.temperature_c,
        }


def forecast_series(station, start, end, model=None):
    """가장 최근 기준시각의 지점 예보값 (start~end, UTC)."""
    qs = ForecastPoint.objects.filter(station=station)
    if model:
        qs = qs.filter(model=model)
    latest = qs.order_by("-issue_time").values_list("issue_time", flat=True).first()
    if latest is None:
        return []
    return list(qs.filter(issue_time=latest, valid_time__gte=start, valid_time__lte=end).order_by("valid_time"))


class WarningLevel(models.TextChoices):
    ADVISORY = "ADVISORY", "주의보"
    WARNING = "WARNING", "경보"


class WeatherWarning(models.Model):
    """기상특보·군 기상경보 (FR-05 특보 요약, 7.1 특보 레이어)."""

    kind = models.CharField("특보 종류", max_length=20, help_text="예: 강풍, 호우, 대설, 뇌우, 풍랑")
    level = models.CharField("단계", max_length=10, choices=WarningLevel.choices)
    area = models.CharField("구역", max_length=100)
    stations = models.ManyToManyField(Station, blank=True, verbose_name="관할 기지")
    issued_at = models.DateTimeField("발표시각")
    valid_until = models.DateTimeField("해제 예정", null=True, blank=True)
    text = models.TextField("내용", blank=True)
    active = models.BooleanField("발효 중", default=True)

    class Meta:
        ordering = ["-issued_at"]
        verbose_name = verbose_name_plural = "기상특보"

    def __str__(self):
        return f"{self.area} {self.kind}{self.get_level_display()}"
