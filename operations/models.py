from django.db import models

from core.models import Station


class MissionProfile(models.Model):
    """임무 유형 (훈련비행, 정상비행, 헬기운항, 공수낙하 등)."""

    name = models.CharField("임무", max_length=50, unique=True)
    keywords = models.CharField("질의 키워드", max_length=200, blank=True, help_text="쉼표 구분")
    description = models.TextField("설명", blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = verbose_name_plural = "임무 유형"

    def __str__(self):
        return self.name

    @property
    def keyword_list(self):
        return [self.name] + [k.strip() for k in self.keywords.split(",") if k.strip()]


class Variable(models.TextChoices):
    VISIBILITY = "visibility_m", "시정(m)"
    CEILING = "ceiling_ft", "운고(ft)"
    CROSSWIND = "crosswind_kt", "측풍(kt)"
    WIND = "wind_speed_kt", "풍속(kt)"
    GUST = "gust_kt", "돌풍(kt)"
    PRECIP = "precip_mm", "강수량(mm/h)"


class Direction(models.TextChoices):
    BELOW = "below", "값이 기준 미만이면 위험 (시정·운고)"
    ABOVE = "above", "값이 기준 초과면 위험 (바람·강수)"


class Threshold(models.Model):
    """기지·임무별 기상 임계값 (FR-04). station 이 비어 있으면 전 기지 공통 기준."""

    mission = models.ForeignKey(MissionProfile, on_delete=models.CASCADE, related_name="thresholds")
    station = models.ForeignKey(Station, null=True, blank=True, on_delete=models.CASCADE,
                                help_text="비우면 공통 기준. 지정하면 해당 기지 기준이 공통 기준을 대체")
    variable = models.CharField("요소", max_length=20, choices=Variable.choices)
    direction = models.CharField("판정 방향", max_length=6, choices=Direction.choices)
    limited_value = models.FloatField("제한 기준")
    nogo_value = models.FloatField("불가 기준")
    reference = models.CharField("근거 규정", max_length=200, blank=True)

    class Meta:
        unique_together = [("mission", "station", "variable")]
        verbose_name = verbose_name_plural = "작전 임계값"

    def __str__(self):
        where = self.station.name if self.station else "공통"
        return f"{self.mission}/{where}/{self.get_variable_display()}"


class Pirep(models.Model):
    """조종사 기상보고 (현행 공군작전 > PIREP 승계)."""

    report_time = models.DateTimeField("보고시각")
    station = models.ForeignKey(Station, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="인근 기지")
    area = models.CharField("구역", max_length=100)
    aircraft = models.CharField("기종", max_length=30, blank=True)
    altitude_ft = models.IntegerField("고도(ft)", null=True, blank=True)
    phenomenon = models.CharField("현상", max_length=50, help_text="예: 난류, 착빙, 구름층")
    intensity = models.CharField("강도", max_length=20, blank=True)
    text = models.TextField("원문", blank=True)

    class Meta:
        ordering = ["-report_time"]
        verbose_name = verbose_name_plural = "PIREP"

    def __str__(self):
        return f"{self.report_time:%m-%d %H:%M} {self.area} {self.phenomenon}"
