from django.db import models

from core.models import Classification


class ImageKind(models.TextChoices):
    RADAR = "radar", "기상레이다"
    SATELLITE = "satellite", "기상위성"


class ImageProduct(models.Model):
    """위성·레이더 영상 메타데이터. 원본은 객체저장소, 메타는 RDB (설계서 4.1).

    색인 시 '원본 임베딩 + 분석결과 텍스트(caption)'를 함께 넣는다 (설계서 5.3).
    """

    kind = models.CharField("종류", max_length=10, choices=ImageKind.choices)
    product = models.CharField("산출물", max_length=50, help_text="예: 합성반사도(CAPPI), 적외(IR105)")
    valid_time = models.DateTimeField("관측시각(UTC)", db_index=True)
    image = models.ImageField("표출 영상", upload_to="imagery/%Y%m%d/")
    data_file = models.FileField("분석용 원자료", upload_to="imagery/%Y%m%d/", blank=True,
                                 help_text="초안: dBZ 그레이스케일 PNG. 운영: HDF5/NetCDF")
    west = models.FloatField("서경계", default=124.0)
    south = models.FloatField("남경계", default=33.0)
    east = models.FloatField("동경계", default=131.0)
    north = models.FloatField("북경계", default=40.5)
    source = models.CharField("출처", max_length=50, default="공군기상단")
    caption = models.TextField("AI 분석 캡션", blank=True)
    classification = models.IntegerField("보안등급", choices=Classification.choices, default=Classification.PUBLIC)

    class Meta:
        ordering = ["-valid_time"]
        verbose_name = verbose_name_plural = "위성·레이더 영상"

    def __str__(self):
        return f"{self.get_kind_display()} {self.product} {self.valid_time:%Y-%m-%d %H:%MZ}"


class Detection(models.Model):
    """강수·뇌우 영역 자동 탐지 결과 (FR-10)."""

    image = models.ForeignKey(ImageProduct, on_delete=models.CASCADE, related_name="detections")
    label = models.CharField("유형", max_length=30)
    max_value = models.FloatField("최대값", help_text="레이더: dBZ")
    lat = models.FloatField("중심 위도")
    lon = models.FloatField("중심 경도")
    area_km2 = models.FloatField("면적(km²)")
    motion_dir = models.IntegerField("이동방향(°)", null=True, blank=True, help_text="진행 방향")
    motion_kt = models.FloatField("이동속도(kt)", null=True, blank=True)
    model_name = models.CharField("탐지 모델", max_length=50, default="threshold-v0")

    class Meta:
        verbose_name = verbose_name_plural = "영상 탐지 결과"

    def __str__(self):
        return f"{self.label} {self.max_value:g}"
