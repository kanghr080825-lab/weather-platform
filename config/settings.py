"""
지능형 전군 통합 기상지원 플랫폼 - Django 설정 (초안)

설계서(안) 반영 사항
- 9장 보안: 국방망 폐쇄망 운용 → 외부 CDN·외부 AI API를 쓰지 않음, 로그인 필수, 보안 헤더
- 3.1 교체 가능한 AI: LLM·검색·탐지 모델을 PLATFORM 설정으로 교체
- 4.2 표준화: 내부 저장은 UTC, 화면 표출은 KST
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]
# Render 배포: 서비스 주소(예: xxx.onrender.com)를 자동으로 허용한다
RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOST:
    ALLOWED_HOSTS.append(RENDER_HOST)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_HOST}")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # 플랫폼 앱 (설계서 6계층 중 데이터·AI·서비스 계층)
    "core",          # 공통: 지점·사용자 역할·감사로그·GIS 지도 홈
    "observations",  # 지상관측(AMOS·ASOS·METAR) 수집·QC·실황
    "forecasts",     # 예보·특보·수치예보 지점값
    "imagery",       # 위성·레이더 영상과 강수/뇌우 탐지
    "operations",    # 작전영향 평가(가/제한/불가)·PIREP·광명제원
    "knowledge",     # 문서·게시판·RAG 검색 색인
    "assistant",     # 대화형(CUI) 에이전트
    "review",        # 예보관 검토·승인·배포 워크플로
    "climate",       # 기상통계: 조건별통계·기온분석·강수량 분석·다중지점 통계 (일 기후자료)
    "briefing",      # 일일 기상 브리핑 (5장): 자동 초안·칸 편집·그리기·배경 업로드
    "graphcast",     # AI기상모델: 미국 NOAA 공개 GraphCast 예보 (지점 시계열·영역 예보도)
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # 운영 모드 정적 파일(CSS·JS·지도·마크) 제공
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.WeatherLoginRequiredMiddleware",  # 화면은 로그인 이동, 예측 API는 JSON 401
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.platform",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# 초안은 SQLite. 운영은 PostgreSQL(+TimescaleDB 시계열, pgvector 벡터검색) 권장.
if os.environ.get("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.environ.get("POSTGRES_USER", ""),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 9}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"   # 표출 시각(KST)
USE_I18N = True
USE_TZ = True              # DB 저장은 UTC

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
# 시연 배포(Render)에서 합성 위성·레이더 영상(media/)을 Django 가 직접 제공. 운영은 웹서버/객체저장소 사용.
SERVE_MEDIA = DEBUG or os.environ.get("DJANGO_SERVE_MEDIA", "0") == "1"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
# 기상위성 원자료 폴더(GK2A 파일명 규칙). 환경변수가 없으면 저장소의 sample_data/gk2a (기상청 천리안2A 실제 영상 17장)를 쓴다.
# 둘 다 없으면 seed_demo 가 합성 위성 영상을 만든다.
_GK2A_SAMPLE = BASE_DIR / "sample_data" / "gk2a"
SAT_DATA_DIR = os.environ.get("SAT_DATA_DIR", str(_GK2A_SAMPLE) if _GK2A_SAMPLE.is_dir() else "")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "core:home"
LOGOUT_REDIRECT_URL = "login"

# 시연 모드: 로그인 화면 없이 시연 계정으로 자동 로그인 (끄려면 DEMO_AUTO_LOGIN=0)
DEMO_AUTO_LOGIN = os.environ.get("DEMO_AUTO_LOGIN", "1") == "1"
DEMO_AUTO_LOGIN_USER = os.environ.get("DEMO_AUTO_LOGIN_USER", "forecaster")
# 브리핑 2쪽 위성·레이더: 1이면 가상(시연용) 영상, 0이면 DB의 최신 영상 (없으면 가상 영상)
BRIEFING_VIRTUAL_IMAGERY = os.environ.get("BRIEFING_VIRTUAL_IMAGERY", "1") == "1"

# ---- 보안 (설계서 9장) ----
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 60 * 60 * 8
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # Render 등 HTTPS 프록시 뒤
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = os.environ.get("DJANGO_SSL_REDIRECT", "1") == "1"
    SECURE_HSTS_SECONDS = 31536000

# ---- 플랫폼 설정: 교체 가능한 AI 구성요소 (설계서 3.1, 5.2) ----
PLATFORM = {
    "NAME": "지능형 전군 통합 기상지원 플랫폼",
    # template: LLM 없이 근거 기반 정형 답변 / openai_compatible: 국방망 내부 추론서버(vLLM 등)
    "LLM_BACKEND": os.environ.get("LLM_BACKEND", "template"),
    # 작전기상 › 비행기지 작전기상·기상통계 › 기후 분석: rokaf-opwx 대시보드 주소.
    # 환경변수 OPWX_URL 이 우선. 비어 있으면 Render 배포에서는 Render 의 rokaf-opwx 서비스,
    # 로컬·LAN 에서는 '이 서버와 같은 호스트:OPWX_PORT' 로 연결
    "OPWX_URL": os.environ.get("OPWX_URL") or (
        "https://rokaf-opwx.onrender.com/" if RENDER_HOST else ""),
    "OPWX_PORT": int(os.environ.get("OPWX_PORT", "8010")),
    "LLM_ENDPOINT": os.environ.get("LLM_ENDPOINT", ""),
    "LLM_MODEL": os.environ.get("LLM_MODEL", ""),
    "LLM_TIMEOUT": int(os.environ.get("LLM_TIMEOUT", "30")),
    # 검색 저장소 (초안: BM25 키워드 검색 / 운영: 벡터+BM25 하이브리드)
    "SEARCH_BACKEND": "knowledge.search.BM25Store",
    # 영상 탐지 모델 플러그인 (초안: 임계값 기반 / 운영: YOLO 계열 등)
    "DETECTOR": "imagery.services.ThresholdDetector",
    # 관측자료 최신성 기준(분) - 신뢰도 등급 산정
    "OBS_FRESH_MINUTES": 90,
    # 지도 범위 (경도 W,E / 위도 S,N)
    "MAP_BBOX": (124.4, 32.9, 130.9, 38.9),  # 남한 중심 (서, 남, 동, 북)
    # 폐쇄망 내부 타일 서버 주소 (비어 있으면 개략 해안선만 표출)
    "MAP_TILE_URL": os.environ.get("MAP_TILE_URL", ""),
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"platform": {"handlers": ["console"], "level": "INFO"}},
}
