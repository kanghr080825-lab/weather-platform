from django.conf import settings
from django.db import models


class Classification(models.IntegerChoices):
    """데이터 보안등급 (설계서 4.3 classification, 9장 접근통제)."""

    PUBLIC = 0, "평문"
    RESTRICTED = 1, "대외비"
    SECRET = 2, "비밀"


class Branch(models.TextChoices):
    AF = "AF", "공군"
    ARMY = "ARMY", "육군"
    NAVY = "NAVY", "해군"
    CIVIL = "CIVIL", "민간공항"
    KMA = "KMA", "기상청"
    GTS = "GTS", "북한(GTS)"


class QCFlag(models.TextChoices):
    PASS = "pass", "정상"
    SUSPECT = "suspect", "의심"
    FAIL = "fail", "오류"


class Station(models.Model):
    """관측지점·기지. 군 기지코드와 ICAO 코드를 매핑한다 (설계서 4.2 표준화)."""

    code = models.CharField("기지코드", max_length=20, unique=True)
    icao = models.CharField("ICAO", max_length=4, blank=True)
    name = models.CharField("지점명", max_length=50)
    aliases = models.CharField("별칭", max_length=200, blank=True, help_text="쉼표 구분. 예: 청주기지,청주공항")
    branch = models.CharField("소속", max_length=8, choices=Branch.choices, default=Branch.AF)
    lat = models.FloatField("위도")
    lon = models.FloatField("경도")
    elevation_m = models.FloatField("해발고도(m)", default=0)
    runways = models.CharField("활주로 방향", max_length=50, blank=True, help_text="예: 06,24")
    is_airbase = models.BooleanField("비행장 여부", default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = verbose_name_plural = "지점"

    def __str__(self):
        return f"{self.name}({self.icao or self.code})"

    @property
    def runway_headings(self):
        """활주로 번호 → 방위각(도). '06,24' → [60, 240]"""
        out = []
        for part in self.runways.split(","):
            part = part.strip().rstrip("LRC")
            if part.isdigit():
                out.append(int(part) * 10 % 360)
        return out

    @property
    def names(self):
        """질의 매칭용 이름 목록 (긴 이름 우선)."""
        items = [self.name, self.icao, self.code] + [a.strip() for a in self.aliases.split(",")]
        return sorted({i for i in items if i}, key=len, reverse=True)


class Role(models.TextChoices):
    FORECASTER = "forecaster", "예보관"
    OPERATOR = "operator", "작전요원"
    COMMANDER = "commander", "지휘관"
    ADMIN = "admin", "체계관리자"


class UserProfile(models.Model):
    """군·부대·직책 기반 역할과 비밀취급 등급 (설계서 6.4, 9장 RBAC)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField("역할", max_length=12, choices=Role.choices, default=Role.OPERATOR)
    branch = models.CharField("군", max_length=8, choices=Branch.choices, default=Branch.AF)
    unit = models.CharField("소속 부대", max_length=100, blank=True)
    clearance = models.IntegerField("취급 등급", choices=Classification.choices, default=Classification.PUBLIC)
    home_station = models.ForeignKey(Station, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="기본 기지")

    class Meta:
        verbose_name = verbose_name_plural = "사용자 프로필"

    def __str__(self):
        return f"{self.user} - {self.get_role_display()}"

    @property
    def can_approve(self):
        return self.role in (Role.FORECASTER, Role.ADMIN)


class AuditLog(models.Model):
    """질의·응답·도구 호출·승인 이력 (설계서 8.3, 9장 감사·추적)."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=50, db_index=True)
    target = models.CharField(max_length=200, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = verbose_name_plural = "감사 로그"

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.user} {self.action}"


class AIFeedback(models.Model):
    """AI 해석에 대한 예보관 평가(좋아요 +1 / 나빠요 -1). 해석 품질 개선·강화학습용 선호 자료로 모은다.

    kind: 해석 종류(sat_report·radar_report·graphcast_report·answer 등), ref: 그 해석을 가리키는 키(시각·변수·메시지 번호 등).
    summary 에는 평가할 때 보이던 해석 문장을 그대로 남겨, 나중에 해석이 바뀌어도 무엇을 평가했는지 알 수 있게 한다.
    """

    class Rating(models.IntegerChoices):
        UP = 1, "좋아요"
        DOWN = -1, "나빠요"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_feedback")
    kind = models.CharField("해석 종류", max_length=30, db_index=True)
    ref = models.CharField("대상", max_length=200, db_index=True)
    rating = models.SmallIntegerField("평가", choices=Rating.choices)
    summary = models.TextField("평가한 해석", blank=True)
    comment = models.CharField("의견", max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "kind", "ref"], name="uniq_ai_feedback_user_target")]
        ordering = ["-updated_at"]
        verbose_name = verbose_name_plural = "AI 해석 평가"

    def __str__(self):
        return f"{self.kind}:{self.ref} {self.get_rating_display()} ({self.user})"
