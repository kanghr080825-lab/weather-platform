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


# 강수대 이동: 북동쪽(약 60°)으로 약 25kt (시간당 경도 +0.45°, 위도 +0.21°)
MOVE_LON_PER_H, MOVE_LAT_PER_H = 0.45, 0.21


# ── 실황 레이더처럼 보이는 강수강도 분포 ─────────────────────────────
# 자연스러운 '자글자글한' 에코: 여러 크기의 무작위 무늬(프랙털 잡음)를 겹치고, 강도는 로그정규 분포로 정한다.
# 대부분 약한 비(1~5mm/h, 초록·파랑), 강수대 안쪽에 강한 세포(10~30mm/h, 노랑~빨강), 50mm/h 이상은 아주 드물다.
TEX_BOX = (116.0, 27.0, 138.0, 46.0)      # 무늬를 만들어 두는 범위(강수대가 움직여도 벗어나지 않게 넉넉히)
TEX_RES = 0.02
_TEX = {}


def _texture(seed):
    """seed 별 프랙털 잡음(평균 0, 표준편차 1). 프로세스마다 한 번 만든다."""
    import numpy as np
    from PIL import Image

    if seed in _TEX:
        return _TEX[seed]
    w, s, e, n = TEX_BOX
    cols, rows = int((e - w) / TEX_RES), int((n - s) / TEX_RES)
    rng = np.random.default_rng(seed)
    acc = np.zeros((rows, cols), dtype=np.float32)
    for size, amp in ((6, 1.0), (14, 0.8), (34, 0.7), (80, 0.6), (190, 0.45), (420, 0.32), (900, 0.2)):
        small = rng.standard_normal((max(2, int(size * rows / cols)), size)).astype(np.float32)
        acc += amp * np.asarray(Image.fromarray(small, "F").resize((cols, rows), Image.BICUBIC))
    acc = (acc - acc.mean()) / acc.std()
    _TEX[seed] = acc
    return acc


def _sample(tex, lon, lat):
    import numpy as np

    w, s, e, n = TEX_BOX
    j = np.clip(((n - lat) / TEX_RES).astype(int), 0, tex.shape[0] - 1)
    i = np.clip(((lon - w) / TEX_RES).astype(int), 0, tex.shape[1] - 1)
    return tex[j, i]


def _envelope(lon, lat):
    """강수대가 있을 만한 정도(0~1): 서해→충남·경기→강원 정체 강수대 + 강원 북부·동해 북부의 약한 비구름."""
    import numpy as np

    (x0, y0), (x1, y1) = AXIS
    c = math.cos(math.radians(37))
    ax, ay = (x1 - x0) * c, y1 - y0
    L2 = ax * ax + ay * ay
    px, py = (lon - x0) * c, lat - y0
    t = (px * ax + py * ay) / L2
    d = np.abs(px * ay - py * ax) / math.sqrt(L2)
    over = np.where(t > 1, t - 1, np.where(t < 0, -t, 0.0))
    band = np.exp(-(d / 0.75) ** 2) * np.exp(-(over / 0.35) ** 2)
    north = 0.55 * np.exp(-(((lon - 129.0) * c) ** 2 / 0.9 + (lat - 38.6) ** 2 / 0.45))
    return np.maximum(band, north)


def rate_grid(lons, lats, hours_ago=0.0):
    """2차원 경위도 배열 → 강수강도(mm/h). hours_ago 만큼 이전 시각(강수대가 남서쪽에 있던 때)의 값.
    무늬는 강수대와 함께 북동쪽으로 움직이고, 시간이 지나며 조금씩 모양이 바뀐다(세포가 생기고 사라진다)."""
    import numpy as np

    lon = lons + MOVE_LON_PER_H * hours_ago
    lat = lats + MOVE_LAT_PER_H * hours_ago
    env = _envelope(lon, lat)
    a = hours_ago * 0.9                                   # 두 무늬를 섞는 비율이 시간에 따라 바뀐다(분산은 그대로)
    cover = math.cos(a) * _sample(_texture(11), lon, lat) + math.sin(a) * _sample(_texture(12), lon, lat)
    inten = math.cos(a) * _sample(_texture(21), lon, lat) + math.sin(a) * _sample(_texture(22), lon, lat)
    wet = cover > (1.05 - 2.2 * env)                      # 강수대 안쪽일수록 비가 오는 면적이 넓다
    median = 0.3 + 1.7 * env                              # 강수대 한가운데 중앙값 약 2mm/h (대부분 초록)
    rate = median * np.exp(1.2 * inten)                   # 꼬리: 강한 세포 10~40mm/h, 50mm/h 이상은 드묾
    return np.where(wet, rate, 0.0)


# 기상청 실황 레이더 강수강도 색표 (mm/h 하한, 색) — 0.1mm/h 미만은 칠하지 않는다
KMA_SCALE = ((0.1, "#00c8ff"), (0.5, "#009bf5"), (1.0, "#0049f5"), (2.0, "#00ff00"), (3.0, "#00be00"), (4.0, "#008c00"),
             (5.0, "#005a00"), (6, "#ffff00"), (7, "#ffdc1f"), (8, "#f9cd00"), (9, "#e0b900"), (10, "#ccaa00"),
             (15, "#ff6600"), (20, "#ff3200"), (25, "#d20000"), (30, "#b40000"), (40, "#e0a9ff"), (50, "#c969ff"),
             (60, "#b329ff"), (70, "#9300e4"), (90, "#b3b4de"), (110, "#4c4eb1"), (150, "#000390"))

# 기상청 레이더 관측소(대략 위치)와 관측 반경(km) — 화면의 '관측 범위(흰 바탕)'를 그린다
RADAR_SITES = (("백령도", 124.63, 37.97), ("관악산", 126.96, 37.44), ("광덕산", 127.28, 38.12), ("강릉", 128.86, 37.75),
               ("오성산", 126.78, 36.00), ("면봉산", 129.00, 36.17), ("구덕산", 129.00, 35.12), ("진도", 126.33, 34.47),
               ("고산", 126.16, 33.29), ("성산", 126.94, 33.39), ("테스트베드", 127.29, 37.21))
RADAR_RANGE_KM = 240


def coverage(lons, lats):
    import numpy as np

    out = np.zeros(np.shape(lons), dtype=bool)
    for _, x, y in RADAR_SITES:
        dx = (lons - x) * 111.32 * math.cos(math.radians(y))
        dy = (lats - y) * 110.57
        out |= dx * dx + dy * dy <= RADAR_RANGE_KM ** 2
    return out


def colorize(rate):
    """강수강도 배열 → RGBA(uint8) — 기상청 색표, 0.1mm/h 미만 투명."""
    import numpy as np

    rgba = np.zeros(rate.shape + (4,), dtype=np.uint8)
    for lo, hexv in KMA_SCALE:
        m = rate >= lo
        rgba[m] = [int(hexv[1:3], 16), int(hexv[3:5], 16), int(hexv[5:7], 16), 255]
    return rgba


def dbz(rate):
    return 10 * math.log10(200 * rate ** 1.6) if rate > 0.05 else -99


def radar_png(bbox, step=0.02, hours_ago=0.0):
    """bbox(서, 남, 동, 북) 를 위경도 등간격 격자로 칠한 레이더 영상(PNG 바이트, 기상청 색표). 관측 범위 밖은 비우고,
    지도 투영(경위도 선형)과 맞는다."""
    import numpy as np
    from PIL import Image

    w, s, e, n = bbox
    cols, rows = int(round((e - w) / step)), int(round((n - s) / step))
    lon2, lat2 = np.meshgrid(w + (np.arange(cols) + 0.5) * step, n - (np.arange(rows) + 0.5) * step)
    rate = np.where(coverage(lon2, lat2), rate_grid(lon2, lat2, hours_ago), 0.0)
    buf = io.BytesIO()
    Image.fromarray(colorize(rate), "RGBA").save(buf, "PNG", optimize=True)
    return buf.getvalue()
