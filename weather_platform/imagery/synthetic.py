"""시연용 합성 기상위성 영상 생성기.

실제 위성자료(GK-2A·HIMAWARI·극궤도 L1B)가 없는 시연 환경에서, 위성·지역·영상 종류·시각을 받아
그럴듯한 영상을 즉석에서 그린다. 같은 입력이면 항상 같은 영상이 나오고, 시간이 흐르면 구름이 이동·변형되어
애니메이션(영상 동화)이 자연스럽게 이어진다.

운영 전환 시 render_frame() 대신 수신 영상 파일을 돌려주도록 views.satellite_frame 만 바꾸면 된다.
해안선은 시연용 개략 근사이며 실제 경계가 아니다.
"""
import io
import math
from datetime import datetime, timedelta, timezone as dt_tz
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw

# ── 선택 항목 ────────────────────────────────────────────
SATELLITES = {
    "gk2a": {"label": "GK-2A", "tag": "GK2A", "interval": 10, "agency": "천리안2A"},
    "himawari": {"label": "HIMAWARI", "tag": "HIMAWARI-9", "interval": 10, "agency": "히마와리9"},
    "polar": {"label": "극궤도위성", "tag": "POLAR", "interval": None, "agency": "극궤도(NOAA/MetOp)"},
}
AREAS = {  # W, S, E, N
    "kp": {"label": "한반도", "bbox": (120.0, 30.0, 134.0, 44.0), "grid": 2},
    "ea": {"label": "동아시아", "bbox": (100.0, 15.0, 150.0, 55.0), "grid": 10},
    "op": {"label": "작전지원", "bbox": (124.0, 33.0, 131.0, 39.5), "grid": 1},
}
PRODUCTS = {
    "rgb": {"label": "합성영상", "tag": "RGB DAY+NIGHT"},
    "true": {"label": "천연색", "tag": "RGB TRUE COLOR"},
    "natural": {"label": "자연색", "tag": "RGB NATURAL COLOR"},
    "ir": {"label": "적외", "tag": "IR 10.5㎛"},
    "vis": {"label": "가시", "tag": "VIS 0.64㎛"},
    "nir": {"label": "근적외", "tag": "NIR 1.6㎛"},
    "visir": {"label": "가시-적외", "tag": "VIS+IR"},
    "wv": {"label": "수증기", "tag": "WV 6.3㎛"},
}
# 극궤도위성 통과 시각(UTC 시, 분, 위성명) — 시연용
POLAR_PASSES = [(1, 40, "MetOp-B AVHRR"), (4, 30, "NOAA-20 VIIRS"), (5, 20, "Suomi-NPP VIIRS"),
                (13, 50, "MetOp-B AVHRR"), (17, 10, "NOAA-20 VIIRS"), (18, 0, "Suomi-NPP VIIRS")]
LATENCY_MIN = 10  # 수신·처리 지연

KST = dt_tz(timedelta(hours=9))
UTC = dt_tz.utc


# ── 프레임 시각 ──────────────────────────────────────────
def latest_time(sat, now=None):
    now = (now or datetime.now(UTC)) - timedelta(minutes=LATENCY_MIN)
    if sat == "polar":
        return _polar_times_until(now, 1)[-1]
    step = SATELLITES[sat]["interval"]
    return now.replace(minute=now.minute - now.minute % step, second=0, microsecond=0)


def _polar_times_until(end, count):
    out, day = [], end.date()
    while len(out) < count:
        for h, m, _ in reversed(POLAR_PASSES):
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=UTC)
            if t <= end:
                out.append(t)
                if len(out) == count:
                    break
        day -= timedelta(days=1)
    return list(reversed(out))


def frame_times(sat, end, count, step_min=None):
    """end(UTC) 이전 count 장의 관측시각. step_min 이 있으면 정지궤도 간격을 그 값으로 한다."""
    end = min(end, latest_time(sat))
    if sat == "polar":
        return _polar_times_until(end, count)
    step = step_min or SATELLITES[sat]["interval"]
    end = end.replace(minute=end.minute - end.minute % SATELLITES[sat]["interval"], second=0, microsecond=0)
    return [end - timedelta(minutes=step * i) for i in range(count - 1, -1, -1)]


def polar_name(t):
    for h, m, name in POLAR_PASSES:
        if (t.hour, t.minute) == (h, m):
            return name
    return "POLAR"


# ── 개략 해안선 (시연용 근사) ─────────────────────────────
KOREA = [[124.4, 40.1], [125.2, 39.6], [125.4, 38.9], [124.8, 38.2], [125.3, 37.7], [126.1, 37.75], [126.6, 37.5],
         [126.8, 37.0], [126.35, 36.85], [126.5, 36.3], [126.65, 35.95], [126.4, 35.4], [126.3, 34.8], [126.45, 34.35],
         [127.0, 34.6], [127.6, 34.7], [128.0, 34.9], [128.6, 34.9], [129.05, 35.1], [129.4, 35.5], [129.57, 36.08],
         [129.4, 36.6], [129.35, 37.1], [129.0, 37.7], [128.6, 38.2], [128.35, 38.6], [127.9, 39.0], [127.45, 39.2],
         [127.6, 39.8], [128.5, 40.1], [129.0, 40.5], [129.7, 40.9], [129.8, 41.5], [130.7, 42.3]]
CHINA = [[108.0, 21.6], [109.8, 21.4], [110.4, 20.3], [111.0, 21.4], [113.0, 22.2], [114.2, 22.3], [116.5, 22.9],
         [118.0, 24.5], [119.5, 26.0], [120.5, 28.0], [121.9, 29.9], [121.0, 30.8], [121.9, 31.7], [120.8, 32.6],
         [120.3, 34.3], [119.2, 35.0], [120.5, 36.1], [122.5, 37.0], [121.5, 37.5], [120.0, 37.6], [118.9, 37.4],
         [118.0, 38.2], [117.6, 38.9], [118.5, 39.1], [119.5, 39.8], [121.0, 40.8], [122.2, 40.5], [121.2, 39.0],
         [122.2, 39.3], [124.4, 40.1]]
RUSSIA = [[130.7, 42.3], [131.5, 43.0], [133.0, 42.8], [135.5, 43.8], [137.5, 45.5], [140.5, 48.5], [141.4, 52.5],
          [140.5, 53.5], [137.0, 54.0], [137.0, 60.0]]
CONTINENT = CHINA + KOREA + RUSSIA + [[95.0, 60.0], [95.0, 21.0], [108.0, 21.6]]
ISLANDS = [
    [[129.6, 33.2], [130.0, 32.6], [130.2, 31.3], [130.7, 31.0], [131.3, 31.4], [131.9, 32.9], [131.0, 33.9],
     [130.4, 33.9], [129.8, 33.6]],  # 규슈
    [[130.9, 34.0], [131.9, 34.7], [133.0, 35.5], [135.2, 35.7], [136.0, 35.7], [136.8, 37.2], [138.5, 37.4],
     [139.5, 38.2], [140.0, 39.5], [139.9, 40.6], [140.4, 41.4], [141.5, 41.2], [142.0, 39.5], [141.0, 38.3],
     [140.9, 36.9], [140.6, 35.6], [139.8, 35.0], [138.8, 34.6], [137.0, 34.6], [136.0, 33.5], [135.0, 33.9],
     [135.3, 34.6], [133.5, 34.4], [132.4, 34.3], [131.0, 33.9]],  # 혼슈
    [[132.0, 33.3], [132.6, 32.8], [133.9, 33.4], [134.7, 33.8], [134.3, 34.2], [133.0, 34.0]],  # 시코쿠
    [[140.0, 41.5], [140.1, 42.6], [141.4, 43.4], [141.7, 45.4], [142.8, 44.6], [144.3, 44.0], [145.6, 43.3],
     [143.3, 42.0], [141.3, 42.5]],  # 홋카이도
    [[142.0, 46.0], [143.5, 46.5], [143.2, 49.0], [144.5, 49.0], [143.0, 52.0], [142.6, 54.3], [142.0, 51.0]],  # 사할린
    [[120.1, 23.0], [120.8, 21.9], [121.5, 23.5], [122.0, 25.0], [121.0, 25.1]],  # 타이완
    [[108.6, 19.2], [109.6, 18.2], [110.6, 18.8], [111.0, 19.6], [110.3, 20.1], [109.2, 20.0]],  # 하이난
    [[120.5, 18.5], [122.2, 18.5], [122.0, 16.0], [121.5, 14.5], [120.6, 14.3], [120.0, 16.0]],  # 루손
    [[126.15, 33.3], [126.5, 33.2], [126.95, 33.45], [126.55, 33.56]],  # 제주
]


# ── 구름·수증기 잡음장 ────────────────────────────────────
F_W, F_N, F_RES = 60.0, 70.0, 0.1  # 경도 60~180, 위도 -10~70, 0.1° 격자
F_SHAPE = (800, 1200)
PERIOD_H = 48.0
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


@lru_cache(maxsize=None)
def _noise(seed):
    rng = np.random.default_rng(seed)
    h, w = F_SHAPE
    out = np.zeros(F_SHAPE, np.float32)
    for cell, amp in [(64, 1.0), (32, 0.55), (16, 0.3), (8, 0.17), (4, 0.09), (2, 0.05)]:
        gh, gw = h // cell + 2, w // cell + 2
        small = Image.fromarray(rng.random((gh, gw)).astype(np.float32), "F")
        big = np.asarray(small.resize((gw * cell, gh * cell), Image.BICUBIC))[:h, :w]
        out += amp * big
    out = (out - out.mean()) / out.std()
    return out


def _sample(field, lon, lat):
    fx = np.clip((lon - F_W) / F_RES, 0, F_SHAPE[1] - 1.001)
    fy = np.clip((F_N - lat) / F_RES, 0, F_SHAPE[0] - 1.001)
    x0, y0 = fx.astype(np.int32), fy.astype(np.int32)
    dx, dy = fx - x0, fy - y0
    return (field[y0, x0] * (1 - dx) * (1 - dy) + field[y0, x0 + 1] * dx * (1 - dy)
            + field[y0 + 1, x0] * (1 - dx) * dy + field[y0 + 1, x0 + 1] * dx * dy)


T_SIZE = 512  # 구름 결용 이음매 없는(타일) 잡음장 한 변 격자 수


@lru_cache(maxsize=None)
def _tile_noise(seed):
    rng = np.random.default_rng(seed)
    out = np.zeros((T_SIZE, T_SIZE), np.float32)
    for cell, amp in [(64, 1.0), (32, 0.6), (16, 0.35), (8, 0.2), (4, 0.1), (2, 0.05)]:
        n = T_SIZE // cell
        small = np.pad(rng.random((n, n)).astype(np.float32), 2, mode="wrap")
        big = np.asarray(Image.fromarray(small, "F").resize(((n + 4) * cell,) * 2, Image.BICUBIC))
        out += amp * big[2 * cell:2 * cell + T_SIZE, 2 * cell:2 * cell + T_SIZE]
    return (out - out.mean()) / out.std()


def _sample_tile(field, lon, lat, res):
    fx = np.mod(lon / res, T_SIZE)
    fy = np.mod(-lat / res, T_SIZE)
    x0, y0 = fx.astype(np.int32) % T_SIZE, fy.astype(np.int32) % T_SIZE
    x1, y1 = (x0 + 1) % T_SIZE, (y0 + 1) % T_SIZE
    dx, dy = fx - np.floor(fx), fy - np.floor(fy)
    return (field[y0, x0] * (1 - dx) * (1 - dy) + field[y0, x1] * dx * (1 - dy)
            + field[y1, x0] * (1 - dx) * dy + field[y1, x1] * dx * dy)


def _advected(seed, lon, lat, hours, u, v, res=None):
    """두 잡음장을 반주기 엇갈려 이동·교차 페이드 → 끊김 없이 계속 흐르는 구름장(평균 0, 표준편차 1).
    res 를 주면 그 격자 간격(°)의 타일 잡음장으로 잘게 갈라진 구름 결을 만든다."""
    ta = hours % PERIOD_H
    tb = (hours + PERIOD_H / 2) % PERIOD_H
    wa = 1 - abs(2 * ta / PERIOD_H - 1)
    wb = 1 - wa
    if res:
        a = _sample_tile(_tile_noise(seed), lon - u * ta, lat - v * ta, res)
        b = _sample_tile(_tile_noise(seed + 1), lon - u * tb, lat - v * tb, res)
    else:
        a = _sample(_noise(seed), lon - u * ta, lat - v * ta)
        b = _sample(_noise(seed + 1), lon - u * tb, lat - v * tb)
    return (wa * a + wb * b) / math.hypot(wa, wb)


def _smooth(x, lo, hi):
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


# ── 지리 격자 ─────────────────────────────────────────────
def image_size(area):
    w, s, e, n = AREAS[area]["bbox"]
    height = 600
    width = round(height * (e - w) * math.cos(math.radians((s + n) / 2)) / (n - s))
    return width, height


@lru_cache(maxsize=None)
def _geo(area):
    w, s, e, n = AREAS[area]["bbox"]
    width, height = image_size(area)
    lon = np.linspace(w, e, width, dtype=np.float32)[None, :].repeat(height, 0)
    lat = np.linspace(n, s, height, dtype=np.float32)[:, None].repeat(width, 1)
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    for poly in [CONTINENT] + ISLANDS:
        draw.polygon([_px(area, x, y) for x, y in poly], fill=255)
    return lon, lat, np.asarray(mask) > 0


def _px(area, lon, lat):
    w, s, e, n = AREAS[area]["bbox"]
    width, height = image_size(area)
    return ((lon - w) / (e - w) * (width - 1), (n - lat) / (n - s) * (height - 1))


def _cos_zenith(t, lon, lat):
    doy = t.timetuple().tm_yday
    dec = math.radians(-23.44 * math.cos(2 * math.pi / 365 * (doy + 10)))
    hour_angle = np.radians((t.hour + t.minute / 60 + lon / 15 - 12) * 15)
    la = np.radians(lat)
    return np.sin(la) * math.sin(dec) + np.cos(la) * math.cos(dec) * np.cos(hour_angle)


# ── 렌더링 ────────────────────────────────────────────────
def _fields(area, t):
    lon, lat, land = _geo(area)
    hours = (t - EPOCH).total_seconds() / 3600
    hi = _advected(11, lon, lat, hours, 0.40, 0.06)
    lo = _advected(23, lon, lat, hours, 0.18, -0.03)
    wv = _advected(37, lon, lat, hours, 0.35, 0.04)
    # 잘게 갈라진 구름 결(같은 바람으로 이동)
    dh = _advected(41, lon, lat, hours, 0.40, 0.06, res=0.025)
    dl = _advected(53, lon, lat, hours, 0.18, -0.03, res=0.015)
    # 위도에 따라 상층운이 많아지도록(편서풍대) 약간 가중
    band = np.exp(-((lat - 36) / 10) ** 2) * 0.3
    ch = _smooth(hi + band + 0.45 * dh, 0.85, 1.9)
    cl = _smooth(lo + 0.55 * dl, 0.55, 1.6) * (1 - 0.6 * ch)
    cosz = _cos_zenith(t, lon, lat)
    day = _smooth(cosz, -0.08, 0.18)
    sun = np.sqrt(np.clip(cosz, 0, 1))
    return lon, lat, land, ch, cl, wv, day, sun


def _render_rgb(product, area, t):
    lon, lat, land, ch, cl, wv, day, sun = _fields(area, t)
    landf = land.astype(np.float32)

    # 밝기온도(K): 해면 288, 지면은 낮에 데워짐 → 하층운 270 → 상층운 222
    t_surf = 288 - landf * (6 - 10 * day)
    tb = t_surf * (1 - cl) + 270 * cl
    tb = tb * (1 - ch) + 222 * ch
    ir = np.clip((305 - tb) / 95, 0, 1)  # 차가울수록 밝게

    # 반사도
    r_surf = 0.05 + landf * 0.12
    vis = r_surf * (1 - cl) + 0.78 * cl
    vis = vis * (1 - 0.75 * ch) + 0.85 * 0.75 * ch
    nir = (0.03 + landf * 0.25) * (1 - cl) + 0.74 * cl
    nir = nir * (1 - 0.7 * ch) + 0.45 * 0.7 * ch  # 빙정운은 1.6㎛ 흡수 → 약간 어둡게(청록빛)
    veg = (0.03 + landf * 0.26) * (1 - cl) + 0.75 * cl
    veg = veg * (1 - 0.75 * ch) + 0.8 * 0.75 * ch

    def stack(r, g, b):
        return np.stack([r, g, b], -1)

    if product == "ir":
        rgb = stack(ir, ir, ir)
    elif product == "vis":
        v = np.clip(vis * sun * 1.15, 0, 1) ** 0.8
        rgb = stack(v, v, v)
    elif product == "nir":
        v = np.clip(nir * sun * 1.2, 0, 1) ** 0.8
        rgb = stack(v, v, v)
    elif product == "wv":
        m = np.clip(0.5 + 0.18 * wv + 0.35 * ch, 0, 1)
        g = 0.12 + 0.8 * m
        rgb = stack(g * (1 - 0.15 * m) + 0.08 * (1 - m), g, np.clip(g + 0.12 * m, 0, 1))
    elif product == "true":
        cloud = np.clip(cl + 0.85 * ch, 0, 1)
        base_r = np.where(land, 0.36, 0.05)
        base_g = np.where(land, 0.40, 0.11)
        base_b = np.where(land, 0.24, 0.26)
        rgb = stack(base_r * (1 - cloud) + 0.95 * cloud, base_g * (1 - cloud) + 0.95 * cloud,
                    base_b * (1 - cloud) + 0.97 * cloud) * (sun * 1.25)[..., None]
        rgb = np.clip(rgb, 0, 1) ** 0.85
    elif product in ("natural", "rgb"):
        nat = np.clip(stack(nir * 1.3, veg * 1.25, vis * 1.2) * (sun * 1.2)[..., None], 0, 1) ** 0.8
        if product == "natural":
            rgb = nat
        else:
            # 야간부: 하층운 분홍~흰색, 상층운 흰색, 바다 남색, 육지 어두운 자주색
            night = stack(0.05 + landf * 0.05 + 0.78 * cl + 0.9 * ch,
                          0.06 + landf * 0.02 + 0.64 * cl + 0.92 * ch,
                          0.16 + landf * 0.04 + 0.70 * cl + 0.95 * ch)
            night = np.clip(night, 0, 1)
            rgb = nat * day[..., None] + night * (1 - day[..., None])
    elif product == "visir":
        base = np.where(day > 0.3, np.clip(vis * sun * 1.15, 0, 1) ** 0.8, ir * 0.85)
        rgb = stack(base, base, base)
        cold = np.clip((240 - tb) / 20, 0, 1)  # 240K 이하 운정 강조
        tint = stack(np.ones_like(cold), 0.85 - 0.6 * cold, 0.2 + 0.3 * cold)
        rgb = rgb * (1 - cold[..., None] * 0.8) + tint * (cold[..., None] * 0.8)
    else:
        raise ValueError(product)
    return np.clip(rgb * 255, 0, 255).astype(np.uint8)


def _polar_swath(area, t):
    """극궤도 관측폭 바깥(자료 없음) 마스크."""
    lon, lat, _ = _geo(area)
    seed = int(t.timestamp()) // 600
    center = 127 + ((seed * 7919) % 40 - 20)
    track = center + (lat - 37) * 0.25 * (1 if t.hour < 12 else -1)
    return np.abs(lon - track) > 16


def _overlay(img, area, coast, grid):
    draw = ImageDraw.Draw(img)
    w, s, e, n = AREAS[area]["bbox"]
    if grid:
        step = AREAS[area]["grid"]
        for x in np.arange(math.ceil(w / step) * step, e + 1e-6, step):
            draw.line([_px(area, x, s), _px(area, x, n)], fill=(120, 130, 140), width=1)
        for y in np.arange(math.ceil(s / step) * step, n + 1e-6, step):
            draw.line([_px(area, w, y), _px(area, e, y)], fill=(120, 130, 140), width=1)
    if coast:
        for poly in [CHINA + KOREA + RUSSIA] + [p + p[:1] for p in ISLANDS]:
            draw.line([_px(area, x, y) for x, y in poly], fill=(235, 215, 60), width=1)
    return img


@lru_cache(maxsize=600)
def render_frame(sat, area, product, t_key, coast=True, grid=False):
    """JPEG 바이트. t_key: 'YYYYmmddHHMM'(UTC)."""
    t = datetime.strptime(t_key, "%Y%m%d%H%M").replace(tzinfo=UTC)
    rgb = _render_rgb(product, area, t)
    if sat == "himawari":  # 관측 각도 차이를 흉내 낸 약간의 색 차이
        rgb = np.clip(rgb.astype(np.int16) + np.array([4, 2, -3], np.int16), 0, 255).astype(np.uint8)
    if sat == "polar":
        rgb[_polar_swath(area, t)] = (28, 30, 34)
    img = _overlay(Image.fromarray(rgb, "RGB"), area, coast, grid)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=86)
    return buf.getvalue()


def frame_title(sat, product, t):
    tag = polar_name(t) if sat == "polar" else SATELLITES[sat]["tag"]
    k = t.astimezone(KST)
    return f"{tag} {PRODUCTS[product]['tag']} {t:%Y-%m-%d %H:%M} UTC ({k:%m-%d %H:%M} KST)"
