"""수신 위성영상 폴더(SAT_data) 색인·표출.

GK-2A 표출 영상 파일명 규칙을 읽어 (지역, 영상, 관측시각) 별로 정리한다.
  gk2a_ami_le1b_rgb-s-true_ea020lc_202611170430.srv.png
  └ 위성  └ 센서·레벨 └ 영상    └ 영역(동아시아 2km LC) └ 관측시각(UTC)
브라우저에서 바로 쓰기엔 원본 PNG(약 5MB)가 무거우므로 축소 JPEG 으로 변환해 메모리에 보관한다.
같은 시각 파일이 중복(예: '... (1).png')이면 하나만 쓴다.
"""
import io
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from PIL import Image

NAME_RE = re.compile(r"^gk2a_ami_le1b_(?P<prod>[a-z0-9-]+)_(?P<area>[a-z]{2})\d{3}[a-z]{2}_(?P<stamp>\d{12})\.srv"
                     r"(?: \(\d+\))?\.(?:png|jpe?g)$", re.I)

# 파일명 영상 코드 → 화면 영상 키 (synthetic.PRODUCTS)
PRODUCT_MAP = {
    "rgb-s-true": "true", "rgb-true": "true",
    "rgb-s-natural": "natural", "rgb-natural": "natural",
    "rgb-s-daynight": "rgb", "rgb-daynight": "rgb",
    "ir105": "ir", "vi006": "vis", "nr016": "nir", "wv063": "wv",
}
# 파일명 영역 코드 → 화면 지역 키 (synthetic.AREAS)
AREA_MAP = {"ea": "ea", "ko": "kp", "kr": "kp"}

DISPLAY_WIDTH = 1000  # 표출용 축소 폭(px)


def data_dir():
    return Path(settings.PLATFORM.get("SAT_DATA_DIR") or "")


def _scan_key():
    d = data_dir()
    if not d.is_dir():
        return ()
    return tuple(sorted((p.name, p.stat().st_mtime) for p in d.iterdir() if p.is_file()))


@lru_cache(maxsize=4)
def _index(key):
    out = {}
    for name, _ in key:
        m = NAME_RE.match(name)
        if not m:
            continue
        prod = PRODUCT_MAP.get(m["prod"].lower())
        area = AREA_MAP.get(m["area"].lower())
        if not (prod and area):
            continue
        t = datetime.strptime(m["stamp"], "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
        files = out.setdefault((area, prod), {})
        # 중복 시각은 사본 표시('(1)')가 없는 원본 이름을 우선
        if t not in files or "(" in files[t]:
            files[t] = name
    return {k: dict(sorted(v.items())) for k, v in out.items()}


def index():
    """{(지역, 영상): {관측시각(UTC): 파일명}} — 폴더 내용이 바뀌면 자동 재색인."""
    return _index(_scan_key())


def available():
    return {k: len(v) for k, v in index().items()}


def frame_times(area, product, end, count):
    times = [t for t in index().get((area, product), {}) if t <= end]
    return times[-count:]


def file_for(area, product, t):
    name = index().get((area, product), {}).get(t)
    return data_dir() / name if name else None


def missing_slots(times, step_min=10):
    """연속 구간 안의 결측 시각(10분 간격 기준)."""
    gaps = []
    for a, b in zip(times, times[1:]):
        n = int((b - a).total_seconds() // 60 // step_min)
        gaps += [a + (b - a) * k / n for k in range(1, n)]
    return gaps


def image_size(area, product):
    files = index().get((area, product))
    if not files:
        return None
    with Image.open(data_dir() / next(iter(files.values()))) as im:
        w, h = im.size
    return DISPLAY_WIDTH, round(h * DISPLAY_WIDTH / w)


@lru_cache(maxsize=64)
def _jpeg(path, mtime):
    with Image.open(path) as im:
        im = im.convert("RGB")
        if im.width > DISPLAY_WIDTH:
            im = im.resize((DISPLAY_WIDTH, round(im.height * DISPLAY_WIDTH / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def render(path):
    return _jpeg(str(path), path.stat().st_mtime)
