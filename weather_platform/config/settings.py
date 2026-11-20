"""
지능형 전군 통합 작전기상지원 플랫폼 - Django 설정 (초안)

설계서(안) 반영 사항
- 9장 보안: 국방망 폐쇄망 운용 → 외부 CDN·외부 AI API를 쓰지 않음, 로그인 필수, 보안 헤더
- 3.1 교체 가능한 AI: LLM·검색·탐지 모델을 PLATFORM 설정으로 교체
- 4.2 표준화: 내부 저장은 UTC, 화면 표출은 KST
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEV_SECRET_KEY = "dev-only-insecure-key-change-me"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", DEV_SECRET_KEY)
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
if not DEBUG and SECRET_KEY == DEV_SECRET_KEY:
    raise RuntimeError("운영 모드(DJANGO_DEBUG=0)에서는 DJANGO_SECRET_KEY 환경변수를 반드시 설정해야 합니다.")
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = []
# Render 는 서비스 주소를 이 환경변수로 알려 준다(예: weather-platform.onrender.com)
_render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if _render_host:
    ALLOWED_HOSTS.append(_render_host)
    CSRF_TRUSTED_ORIGINS.append(f"https://{_render_host}")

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
    "climate",       # 기후: 기상전망(PPT 슬라이드 표출)·분석
    "review",     # 예보관 검토·승인·배포 워크플로
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",  # 모든 화면 로그인 필수
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
if not DEBUG:
    # 운영(gunicorn)에서는 Django 가 정적 파일(CSS·JS)을 직접 내주지 않으므로 WhiteNoise 가 대신 서빙한다
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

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
            "NAME": os.environ.get("DJANGO_DB_PATH") or BASE_DIR / "db.sqlite3",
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
MEDIA_URL = "media/"
MEDIA_ROOT = os.environ.get("DJANGO_MEDIA_ROOT") or BASE_DIR / "media"
if not DEBUG:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "core:home"
LOGOUT_REDIRECT_URL = "login"

# ---- 보안 (설계서 9장) ----
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 60 * 60 * 8
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # Render 등 프록시 뒤에서 https 요청으로 인식
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = os.environ.get("DJANGO_SSL_REDIRECT", "1") == "1"
    SECURE_HSTS_SECONDS = 31536000

# ---- 플랫폼 설정: 교체 가능한 AI 구성요소 (설계서 3.1, 5.2) ----
PLATFORM = {
    "NAME": "지능형 전군 통합 작전기상지원 플랫폼",
    # template: LLM 없이 근거 기반 정형 답변 / openai_compatible: 국방망 내부 추론서버(vLLM 등)
    "LLM_BACKEND": os.environ.get("LLM_BACKEND", "template"),
    "LLM_ENDPOINT": os.environ.get("LLM_ENDPOINT", ""),
    "LLM_MODEL": os.environ.get("LLM_MODEL", ""),
    "LLM_API_KEY": os.environ.get("LLM_API_KEY", ""),  # 추론서버 접속 키 (저장소에 적지 않는다)
    "LLM_TIMEOUT": int(os.environ.get("LLM_TIMEOUT", "30")),
    # 검색 저장소 (초안: BM25 키워드 검색 / 운영: 벡터+BM25 하이브리드)
    "SEARCH_BACKEND": "knowledge.search.BM25Store",
    # 영상 탐지 모델 플러그인 (초안: 임계값 기반 / 운영: YOLO 계열 등)
    "DETECTOR": "imagery.services.ThresholdDetector",
    # 관측자료 최신성 기준(분) - 신뢰도 등급 산정
    "OBS_FRESH_MINUTES": 90,
    # 지도 범위 (경도 W,E / 위도 S,N)
    "MAP_BBOX": (124.0, 33.0, 131.0, 40.5),
    # 폐쇄망 내부 타일 서버 주소 (비어 있으면 개략 해안선만 표출)
    "MAP_TILE_URL": os.environ.get("MAP_TILE_URL", ""),
    # 수신 위성영상 폴더 (GK-2A 표출 PNG, 예: gk2a_ami_le1b_rgb-s-true_ea020lc_202611170430.srv.png)
    "SAT_DATA_DIR": os.environ.get("SAT_DATA_DIR", str(BASE_DIR.parent / "SAT_data")),
    # 지상일기도 폴더 (surf_YYYYMMDDHH.png, 시각은 UTC)
    "SURFACE_DATA_DIR": os.environ.get("SURFACE_DATA_DIR", str(BASE_DIR.parent / "surface")),
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"platform": {"handlers": ["console"], "level": "INFO"}},
}
