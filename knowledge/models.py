from django.db import models

from core.models import Classification, QCFlag, Station

REPOSITORY_PDF_SOURCE = "localLLM_data"


class DocType(models.TextChoices):
    REGULATION = "regulation", "규정·지침"
    MANUAL = "manual", "교범"
    TECH = "tech", "기상기술자료"
    CASE = "case", "과거 사례"
    ARTICLE = "article", "기상기후 주요기사"


class Document(models.Model):
    """기상기술자료·교범·규정·사례·기사 (문서저장소 + Vector DB, 설계서 4.1)."""

    title = models.CharField("제목", max_length=200)
    doc_type = models.CharField("유형", max_length=12, choices=DocType.choices)
    source = models.CharField("출처", max_length=100, blank=True)
    author = models.CharField("작성자", max_length=50, blank=True)
    published_at = models.DateTimeField("작성일")
    body = models.TextField("본문")
    attachment = models.FileField("첨부(HWP·PDF)", upload_to="docs/", blank=True)
    classification = models.IntegerField("보안등급", choices=Classification.choices, default=Classification.PUBLIC)
    station = models.ForeignKey(Station, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="관련 기지")
    views = models.IntegerField("조회수", default=0)

    class Meta:
        ordering = ["-published_at"]
        verbose_name = verbose_name_plural = "문서"

    def __str__(self):
        return self.title


class DataType(models.TextChoices):
    DOC = "doc", "문서"
    RADAR = "radar", "레이더"
    SATELLITE = "satellite", "위성"
    FORECAST = "forecast", "예보문"
    NWP_SUMMARY = "nwp_summary", "수치예보 요약"
    CASE = "case", "과거 사례"


class IndexEntry(models.Model):
    """검색 색인 단위(청크) + 공통 메타데이터 스키마 (설계서 4.3).

    embedding 은 운영 단계에서 Vector DB(pgvector 등)로 옮긴다. 초안은 BM25 키워드 검색.
    """

    data_type = models.CharField(max_length=12, choices=DataType.choices, db_index=True)
    source_model = models.CharField(max_length=50)
    source_id = models.IntegerField()
    chunk_no = models.IntegerField(default=0)
    title = models.CharField(max_length=200)
    url = models.CharField(max_length=300, blank=True)
    text = models.TextField()
    valid_time = models.DateTimeField(null=True, blank=True, db_index=True)
    issue_time = models.DateTimeField(null=True, blank=True)
    station = models.ForeignKey(Station, null=True, blank=True, on_delete=models.SET_NULL)
    west = models.FloatField(null=True, blank=True)
    south = models.FloatField(null=True, blank=True)
    east = models.FloatField(null=True, blank=True)
    north = models.FloatField(null=True, blank=True)
    variable = models.CharField(max_length=50, blank=True)
    source = models.CharField(max_length=100, blank=True)
    version = models.CharField(max_length=50, blank=True)
    classification = models.IntegerField(choices=Classification.choices, default=Classification.PUBLIC, db_index=True)
    qc_flag = models.CharField(max_length=8, choices=QCFlag.choices, default=QCFlag.PASS)
    blocked = models.BooleanField(default=False, help_text="프롬프트 인젝션 의심 등으로 검색 제외")
    embedding = models.JSONField(null=True, blank=True)

    class Meta:
        unique_together = [("source_model", "source_id", "chunk_no")]
        verbose_name = verbose_name_plural = "검색 색인"

    def __str__(self):
        return f"[{self.data_type}] {self.title} #{self.chunk_no}"
