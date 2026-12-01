"""시연용 가상 악기상(집중호우) 시나리오 — 지도 '강수' 모드와 '레이더' 겹치기에만 쓴다.

실제 자료가 아니다. 화면 기능(내삽 분포·레이더 색)이 잘 표현되는지 보이기 위한 값이며, 화면에는 항상
'시연(가상 집중호우)'으로 표시한다. settings.PLATFORM["DEMO_SEVERE"] = False(환경변수 DEMO_SEVERE=0)로 끈다.

시나리오: 서해 → 충남·경기남부 → 강원영서로 이어지는 정체 강수대(장마전선형)와 그 안의 강한 대류 세포.
- 일강수: 강수대 중심 최대 약 260mm, 중심에서 멀어질수록 가우스 모양으로 줄어든다.
- 레이더: 같은 강수대의 순간 강우강도(mm/h)를 Z=200R^1.6 으로 반사도(dBZ)로 바꿔 색을 칠한다.
"""
import io
import math

from django.conf import settings

# 강수대 축: 서해(125.6E, 36.0N) → 강원영서(128.7E, 37.9N)
AXIS = ((125.6, 36.0), (128.7, 37.9))
DAY_PEAK, DAY_WIDTH = 260.0, 0.42          # 일강수 최대(mm), 폭(°)
RATE_PEAK, RATE_WIDTH = 45.0, 0.26         # 순간 강우강도 최대(mm/h), 폭(°)
# 강수대 안의 강한 대류 세포: (경도, 위도, mm/h, 반경°)
CELLS = ((126.5, 36.75, 95, 0.16), (127.1, 37.05, 80, 0.13), (127.75, 37.35, 70, 0.15), (126.0, 36.35, 60, 0.12),
         (128.3, 37.7, 50, 0.12))
LABEL = "시연(가상 집중호우)"


def enabled():
    return settings.PLATFORM.get("DEMO_SEVERE", True)


def _axis_coords(lon, lat):
    """강수대 축 기준 (축 방향 0~1 위치, 축에서의 거리°)."""
    (x0, y0), (x1, y1) = AXIS
    c = math.cos(math.radians(37))
    ax, ay = (x1 - x0) * c, y1 - y0
    px, py = (lon - x0) * c, lat - y0
    L2 = ax * ax + ay * ay
    t = (px * ax + py * ay) / L2
    d = abs(px * ay - py * ax) / math.sqrt(L2)
    return t, d


def _taper(t):
    """축 양 끝에서 약해진다 (t<0 · t>1 바깥으로 갈수록 0)."""
    if 0 <= t <= 1:
        return 1.0
    return math.exp(-((t - 1 if t > 1 else -t) / 0.18) ** 2)


def daily_rain(lon, lat):
    t, d = _axis_coords(lon, lat)
    v = DAY_PEAK * math.exp(-(d / DAY_WIDTH) ** 2) * _taper(t) * (0.75 + 0.25 * math.sin(t * math.pi))
    return round(max(0.0, v - 0.5), 1)


def rain_rate(lon, lat):
    t, d = _axis_coords(lon, lat)
    v = RATE_PEAK * math.exp(-(d / RATE_WIDTH) ** 2) * _taper(t)
    # 가장자리 층운형 약한 비 (넓고 옅게)
    v += 3.0 * math.exp(-(d / 0.9) ** 2) * _taper(t)
    c = math.cos(math.radians(37))
    for cx, cy, peak, r in CELLS:
        v += peak * math.exp(-(((lon - cx) * c) ** 2 + (lat - cy) ** 2) / (r * r))
    # 세포 사이의 자잘한 변동 (같은 위치는 늘 같은 값)
    v *= 0.85 + 0.15 * math.sin(lon * 23.0) * math.cos(lat * 19.0)
    return v


# 레이더 반사도 색 (dBZ 하한, RGBA) — 기상청·RainViewer 레이더 색에 가깝게
DBZ_COLORS = ((10, (122, 205, 255, 150)), (15, (64, 170, 255, 175)), (20, (20, 110, 240, 190)), (25, (30, 190, 70, 200)),
              (30, (20, 150, 40, 210)), (35, (250, 230, 40, 215)), (40, (250, 170, 20, 220)), (45, (240, 90, 20, 225)),
              (50, (220, 20, 30, 230)), (55, (190, 0, 120, 235)), (60, (130, 20, 200, 240)))


def dbz(rate):
    return 10 * math.log10(200 * rate ** 1.6) if rate > 0.05 else -99


def radar_png(bbox, step=0.03):
    """bbox(서, 남, 동, 북) 를 위경도 등간격 격자로 칠한 레이더 영상(PNG 바이트). 지도 투영(경위도 선형)과 맞는다."""
    from PIL import Image

    w, s, e, n = bbox
    cols, rows = int(round((e - w) / step)), int(round((n - s) / step))
    img = Image.new("RGBA", (cols, rows), (0, 0, 0, 0))
    px = img.load()
    for j in range(rows):
        lat = n - (j + 0.5) * step
        for i in range(cols):
            z = dbz(rain_rate(w + (i + 0.5) * step, lat))
            col = None
            for lo, rgba in DBZ_COLORS:
                if z >= lo:
                    col = rgba
            if col:
                px[i, j] = col
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
