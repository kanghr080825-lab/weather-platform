"""NOAA 공개 버킷의 GraphCast(GFS 초기장) 예보 파일 위치와 표출 변수 정의.

원천: s3://noaa-oar-mlwp-data/GRAP_v100_GFS/YYYY/MMDD/ (하루 2회, 00·12 UTC 초기화)
파일 1개는 약 5.7GB 이므로 전체를 내려받지 않고 필요한 변수·영역만 HTTP 부분 읽기로 가져온다.
"""

import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

BUCKET = "https://noaa-oar-mlwp-data.s3.amazonaws.com"
PREFIX = "GRAP_v100_GFS"
PUBLISH_DELAY = timedelta(hours=8)  # 초기시각 후 파일이 올라오기까지 걸리는 시간(관측상 약 8시간)
STEP_H = 6  # 예보 간격(시간)
MAX_LEAD_H = 240  # 10일 예보
CHECK_TIMEOUT = 10  # 원천 존재 확인 제한 시간(초)

# 화면에 쓰는 변수: 키 -> (표시 이름, 단위, 색 띠 최소·최대)
FIELDS = {
    "t2m_c": ("2m 기온", "℃", (-20.0, 35.0)),
    "msl_hpa": ("해면기압", "hPa", (980.0, 1040.0)),
    "wind_ms": ("10m 풍속", "m/s", (0.0, 25.0)),
    "precip_mm": ("6시간 강수량", "mm", (0.0, 30.0)),
}

# 원천 파일의 변수 이름 (netCDF)
SOURCE_VARS = ("t2", "msl", "u10", "v10", "apcp")


def run_url(init):
    """초기시각(UTC)에 해당하는 원천 파일 주소."""
    return f"{BUCKET}/{PREFIX}/{init:%Y}/{init:%m%d}/{PREFIX}_{init:%Y%m%d%H}_f000_f240_06.nc"


def exists(url):
    """원천 파일이 공개되어 있는지 확인한다 (내려받지 않고 HEAD 요청만 보낸다)."""
    request = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=CHECK_TIMEOUT) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def latest_available_init(now=None, tries=4):
    """공개된 가장 최근 초기시각(UTC). 찾지 못하면 None."""
    now = now or datetime.now(timezone.utc)
    candidate = (now - PUBLISH_DELAY).replace(minute=0, second=0, microsecond=0)
    candidate = candidate.replace(hour=12 if candidate.hour >= 12 else 0)
    for _ in range(tries):
        if exists(run_url(candidate)):
            return candidate
        candidate -= timedelta(hours=12)
    return None
