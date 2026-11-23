from django.db import models

from core.models import QCFlag, Station


class ObsSource(models.TextChoices):
    AMOS = "AMOS", "AMOS(항공자동기상관측)"
    ASOS = "ASOS", "ASOS(종관자동기상관측)"
    METAR = "METAR", "METAR(정시관측전문)"
    AWS = "AWS", "AWS"


class Observation(models.Model):
    """지상관측 표준 레코드. 시각은 UTC, 단위는 kt·m·ft·℃·inHg·mm 로 통일 (설계서 4.2)."""

    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="observations", verbose_name="지점")
    obs_time = models.DateTimeField("관측시각(UTC)", db_index=True)
    source = models.CharField("자료원", max_length=8, choices=ObsSource.choices, default=ObsSource.AMOS)
    wind_dir = models.IntegerField("풍향(°)", null=True, blank=True)
    wind_speed_kt = models.FloatField("풍속(kt)", null=True, blank=True)
    gust_kt = models.FloatField("돌풍(kt)", null=True, blank=True)
    visibility_m = models.FloatField("시정(m)", null=True, blank=True)
    ceiling_ft = models.FloatField("운고(ft)", null=True, blank=True)
    clouds = models.CharField("하늘상태", max_length=60, blank=True, help_text="예: 4SC015 6AS080")
    weather = models.CharField("현천", max_length=20, blank=True, help_text="예: -RA, BR, TS")
    temperature_c = models.FloatField("기온(℃)", null=True, blank=True)
    dewpoint_c = models.FloatField("이슬점(℃)", null=True, blank=True)
    humidity = models.FloatField("습도(%)", null=True, blank=True)
    qnh_inhg = models.FloatField("QNH(inHg)", null=True, blank=True)
    precip_mm = models.FloatField("강수량(mm/h)", null=True, blank=True)
    qc_flag = models.CharField("QC", max_length=8, choices=QCFlag.choices, default=QCFlag.PASS)
    qc_notes = models.CharField("QC 내용", max_length=200, blank=True)
    detail = models.JSONField("확장 항목", default=dict, blank=True, help_text=(
        "AMOS 화면용 값. main/sub(끝별 2·10분 통계, RVR, 2층 운고), env(기압, WBGT, SDCON 등). "
        "시연 데이터는 가상값이다. 내부 DB 스키마가 정해지면 열로 옮긴다."))

    class Meta:
        ordering = ["-obs_time"]
        unique_together = [("station", "obs_time", "source")]
        indexes = [models.Index(fields=["station", "-obs_time"])]
        verbose_name = verbose_name_plural = "지상관측"

    def __str__(self):
        return f"{self.station.name} {self.obs_time:%Y-%m-%d %H:%MZ}"

    def as_values(self):
        return {
            "wind_dir": self.wind_dir, "wind_speed_kt": self.wind_speed_kt, "gust_kt": self.gust_kt,
            "visibility_m": self.visibility_m, "ceiling_ft": self.ceiling_ft, "precip_mm": self.precip_mm,
            "temperature_c": self.temperature_c,
        }


def latest_observations(stations=None):
    """지점별 최신 관측 1건."""
    qs = Observation.objects.select_related("station")
    if stations is not None:
        qs = qs.filter(station__in=stations)
    latest = {}
    for ob in qs.order_by("station_id", "-obs_time"):
        latest.setdefault(ob.station_id, ob)
    return latest
