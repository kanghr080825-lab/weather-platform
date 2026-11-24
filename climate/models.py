from django.db import models

from core.models import Station


class DailyClimate(models.Model):
    """지점별 일 기후자료 (기상청 기후통계의 '일자료'에 해당). 결측은 NULL 로 둔다.

    단위: 기온 ℃, 강수 mm, 풍속 m/s, 습도 %, 일조 hr. 날짜는 현지(KST) 기준 날짜다.
    """

    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="daily_climate", verbose_name="지점")
    date = models.DateField("날짜(KST)", db_index=True)
    ta_avg = models.FloatField("평균기온(℃)", null=True, blank=True)
    ta_max = models.FloatField("최고기온(℃)", null=True, blank=True)
    ta_min = models.FloatField("최저기온(℃)", null=True, blank=True)
    dtr = models.FloatField("일교차(℃)", null=True, blank=True)
    rn_day = models.FloatField("일강수량(mm)", null=True, blank=True)
    rn_max1h = models.FloatField("1시간최다강수량(mm)", null=True, blank=True)
    ws_avg = models.FloatField("평균풍속(m/s)", null=True, blank=True)
    ws_max = models.FloatField("최대풍속(m/s)", null=True, blank=True)
    ws_gust = models.FloatField("최대순간풍속(m/s)", null=True, blank=True)
    hm_avg = models.FloatField("평균습도(%)", null=True, blank=True)
    hm_min = models.FloatField("최저습도(%)", null=True, blank=True)
    ss_hr = models.FloatField("일조시간(hr)", null=True, blank=True)

    class Meta:
        unique_together = [("station", "date")]
        verbose_name = verbose_name_plural = "일 기후자료"

    def __str__(self):
        return f"{self.station.name} {self.date:%Y-%m-%d}"
