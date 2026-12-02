"""적외(IR) 위성영상 — 기상청 적외 영상처럼 흑백(차가울수록 흰색)으로 그린다.

- 자료: NASA GIBS 히마와리-9 AHI 적외(Band 13, 10.4µm). GIBS 는 이 영상을 색표(차가운 구름에 파랑·초록·빨강)로만
  주므로, 색표로 밝기온도를 되찾은 뒤(imagery/sat_report.py 와 같은 방법) 온도를 회색으로 다시 칠한다.
- 저장 영상: 인터넷 조회가 안 되면 저장소에 넣어 둔 지난 영상(imagery/sample_data/sat_ir/ir_<UTC yyyymmddHHMM>.png)을
  그 시각 그대로 보여 준다. 저장 영상은 `python manage.py save_imagery_samples` 로 만든다.
- 영상 PNG 는 회색+투명(LA, 자료 없는 곳만 투명). 메인 지도에서는 땅 아래에 깔고 해안선·경계선만 위에 그린다.
"""
import io
import logging
import re
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from pathlib import Path

import numpy as np
from django.conf import settings
from django.core.cache import cache

from . import sat_report

log = logging.getLogger(__name__)

BBOX = (116.0, 28.0, 136.0, 45.0)          # 서, 남, 동, 북 — 한반도와 주변(중국 동부·일본 서부)
RES = sat_report.RES                        # GIBS 2km 격자 한 칸
COLS = int(round((BBOX[2] - BBOX[0]) / RES))
ROWS = int(round((BBOX[3] - BBOX[1]) / RES))
T_WARM, T_COLD = 35.0, -70.0                # 이 온도 이상은 검정, 이하는 흰색
GAMMA = 0.7                                 # 중간 밝기를 올려 지면은 중간 회색, 구름은 흰색(기상청 적외 영상 느낌)
STEP_MIN = 10
COUNT = 6
STORE_DIR = Path(settings.BASE_DIR) / "imagery" / "sample_data" / "sat_ir"
KST = dt_timezone(timedelta(hours=9))
VERSION = "v2"
SOURCE = "NASA GIBS · Himawari-9 AHI 적외(Band 13, 10.4µm)"


# ── 색표 → 밝기온도 ──
def _cold_grays():
    """색표에서 아주 차가운 회색 구간(-60℃ 미만)만 따로: sat_report.colormap() 은 따뜻한 회색과 겹쳐 뺀다."""
    data = cache.get("satir:coldgray")
    if data:
        return data
    xml = sat_report._fetch(sat_report.COLORMAP_URL).decode("utf-8")
    rgb, temp = [], []
    for r, g, b, lo, hi in re.findall(
            r'rgb="(\d+),(\d+),(\d+)" transparent="false" sourceValue="[(\[]([^,]+),([^\])]+)[\])]"', xml):
        if r == g == b and "INF" not in lo and "INF" not in hi:
            t = (float(lo) + float(hi)) / 2
            if t < -60:
                rgb.append(int(r))
                temp.append(t)
    data = (rgb, temp)
    cache.set("satir:coldgray", data, 86400)
    return data


def _near_any(mask, r):
    """mask 의 참 칸에서 r 칸 안에 있는지 (상자 합)."""
    m = mask.astype(np.int32)
    c = np.pad(m, ((r + 1, r), (r + 1, r))).cumsum(0).cumsum(1)
    s = c[2 * r + 1:, 2 * r + 1:] - c[:-2 * r - 1, 2 * r + 1:] - c[2 * r + 1:, :-2 * r - 1] + c[:-2 * r - 1, :-2 * r - 1]
    return s > 0


def temperature(png, cmap, cold):
    """GIBS 색 PNG → 밝기온도(℃). 화면용이라 섞인 색도 가장 가까운 색표 색으로 읽고, 자료 없는 칸만 NaN."""
    from PIL import Image

    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))
    h, w, _ = a.shape
    code = (a[..., 0].astype(np.int32) << 16) | (a[..., 1].astype(np.int32) << 8) | a[..., 2].astype(np.int32)
    uniq, inv = np.unique(code.ravel(), return_inverse=True)
    urgb = np.stack([(uniq >> 16) & 255, (uniq >> 8) & 255, uniq & 255], axis=1)
    keys = np.asarray(cmap[0], dtype=np.int32)
    temps = np.asarray(cmap[1], dtype=np.float32)
    t = temps[((urgb[:, None, :] - keys[None, :, :]) ** 2).sum(-1).argmin(1)][inv].reshape(h, w)
    # 차가운 회색: 회색 화소인데 가까이에 -58℃ 미만(빨강·분홍) 구름이 있으면 차가운 회색 구간으로 읽는다
    if cold[0]:
        gray = (a[..., 0] == a[..., 1]) & (a[..., 1] == a[..., 2])
        near = _near_any(t < -58, 4) & gray
        if near.any():
            cg = np.asarray(cold[0], dtype=np.int32)
            ct = np.asarray(cold[1], dtype=np.float32)
            v = a[..., 0][near].astype(np.int32)
            t[near] = ct[np.abs(v[:, None] - cg[None, :]).argmin(1)]
    t[a[..., 3] == 0] = np.nan
    return t


def gray_png(t):
    """밝기온도 → 회색(차가울수록 흰색) + 투명(자료 없음) PNG."""
    from PIL import Image

    v = np.clip((T_WARM - np.nan_to_num(t, nan=T_WARM)) / (T_WARM - T_COLD), 0, 1) ** GAMMA
    la = np.zeros(t.shape + (2,), dtype=np.uint8)
    la[..., 0] = np.round(v * 255).astype(np.uint8)
    la[..., 1] = np.where(np.isnan(t), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(la, "LA").save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ── 시각 ──
def to_ts(when):
    return int(when.timestamp())


def gibs_str(ts):
    return datetime.fromtimestamp(ts, dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def label(ts):
    return datetime.fromtimestamp(ts, KST).strftime("%m-%d %H:%M")


def latest_ts():
    """GIBS 가 알려 준 최신 영상 시각(유닉스 초, 10분 단위)."""
    from core import live_weather

    t = live_weather._gibs_latest_time()
    if not t:
        raise ValueError("GIBS 최신 시각 없음")
    when = datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt_timezone.utc)
    return to_ts(when) // 600 * 600


# ── 영상 만들기·읽기 ──
def render(ts):
    """GIBS 에서 받아 흑백 적외 PNG 를 만든다(6시간 캐시)."""
    key = f"satir:png:{VERSION}:{ts}"
    png = cache.get(key)
    if png:
        return png
    raw = sat_report._fetch(sat_report.WMS, {
        "SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0", "LAYERS": sat_report.LAYER, "STYLES": "",
        "CRS": "EPSG:4326", "BBOX": f"{BBOX[1]},{BBOX[0]},{BBOX[3]},{BBOX[2]}", "WIDTH": COLS, "HEIGHT": ROWS,
        "FORMAT": "image/png", "TIME": gibs_str(ts)})
    t = temperature(raw, sat_report.colormap(), _cold_grays())
    if np.isnan(t).mean() > 0.9:
        raise ValueError("no imagery at " + gibs_str(ts))
    png = gray_png(t)
    cache.set(key, png, 6 * 3600)
    return png


def _stored_path(ts):
    return STORE_DIR / f"ir_{datetime.fromtimestamp(ts, dt_timezone.utc):%Y%m%d%H%M}.png"


def stored():
    """저장 영상 시각 목록 (오래된 것 → 최신)."""
    out = []
    for p in sorted(STORE_DIR.glob("ir_*.png")):
        m = re.match(r"ir_(\d{12})\.png$", p.name)
        if m:
            out.append(to_ts(datetime.strptime(m.group(1), "%Y%m%d%H%M").replace(tzinfo=dt_timezone.utc)))
    return out


def png_for(ts):
    """프레임 PNG: 저장 영상이 있으면 그것을, 없으면 GIBS 에서 만든다(이틀 안의 10분 단위 시각만)."""
    p = _stored_path(ts)
    if p.is_file():
        return p.read_bytes()
    now = datetime.now(dt_timezone.utc).timestamp()
    if ts % 600 or not (now - 2 * 86400 <= ts <= now + 600) or not sat_report.enabled():
        raise ValueError("허용하지 않는 시각")
    return render(ts)


def frames(count=COUNT):
    """화면 프레임 [{ts, time_kst, stored}] (오래된 것 → 최신)와 실시간 여부.
    최신 인터넷 영상을 실제로 만들어 보고, 안 되면 저장 영상으로 대신한다."""
    if sat_report.enabled():
        try:
            last = latest_ts()
            render(last)
            ts = [last - 600 * k for k in range(count - 1, -1, -1)]
            return [{"ts": t, "time_kst": label(t), "stored": False} for t in ts], True
        except Exception as exc:  # noqa: BLE001 — 인터넷 영상이 안 되면 저장 영상
            log.warning("satellite IR live failed: %s", exc)
    ts = stored()[-count:]
    return [{"ts": t, "time_kst": label(t), "stored": True} for t in ts], False


def latest_frame():
    """지도 겹치기용 최신 프레임 하나 {ts, time_kst, stored} 또는 None."""
    fl, _ = frames(count=1)
    return fl[-1] if fl else None
