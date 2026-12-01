"""위성영상 분석 보고서 (기상관측실황 › 위성/레이다 › 위성).

화면에 보이는 영상 시각과 같은 시각의 히마와리-9 적외 영상(AHI Band 13, 10.4µm)을 NASA GIBS 에서 받아
색을 구름꼭대기 밝기온도(℃)로 바꾼 뒤, 지역별 구름 양·상층운·대류운, 3시간 변화, 구름대 이동을 계산해
보고서 형태로 돌려준다. 문장은 계산값으로 조립한다(생성형 AI 를 쓰지 않으며 수치를 지어내지 않는다).

- 영상은 EPSG:4326(경위도) 격자라 지역 경계를 정확히 자를 수 있다. 원래 해상도(2km, 0.017578125°)에 맞춰 받는다.
- 기준: 구름 < 0℃ · 중상층운 < -20℃ · 상층운 < -35℃ · 발달한 대류운 < -50℃ (적외 영상은 낮은 구름·안개를 잘 못 잡는다)
- 인터넷 조회(settings.PLATFORM["LIVE_WEATHER"])가 꺼져 있거나 조회에 실패하면 available=False 로 돌려준다.
"""
import io
import logging
import math
import re
import urllib.parse
import urllib.request
from datetime import timedelta
from datetime import timezone as dt_timezone

import numpy as np
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

log = logging.getLogger(__name__)

WMS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
LAYER = "Himawari_AHI_Band13_Clean_Infrared"
COLORMAP_URL = "https://gibs.earthdata.nasa.gov/colormaps/v1.3/Clean_Longwave_Infrared_Window_Band.xml"
HEADERS = {"User-Agent": "weather-platform/1.0 (demo)"}
RES = 9 / 512                                   # 0.017578125° = GIBS 2km 격자 한 칸
W, N = 117.5625, 45.0                           # 격자에 맞춘 왼쪽 위 모서리
COLS, ROWS = 1024, 880                          # → 동쪽 135.5625°, 남쪽 29.53125°
E, S = W + COLS * RES, N - ROWS * RES
CLOUD, MID, HIGH, DEEP = 0.0, -20.0, -35.0, -50.0
KST = dt_timezone(timedelta(hours=9))
VERSION = "v3"

# 보고서 지역 (서, 남, 동, 북). 사각형 근사이므로 경계 부근은 이웃 지역이 섞일 수 있다
REGIONS = [
    ("land", "북한 북부", (126.0, 40.0, 130.7, 43.0)),
    ("land", "북한 서부", (124.3, 37.7, 127.0, 40.0)),
    ("land", "북한 동부", (127.0, 38.4, 129.5, 40.0)),
    ("land", "수도권", (126.4, 36.9, 127.6, 38.0)),
    ("land", "강원 영서", (127.5, 37.0, 128.6, 38.3)),
    ("land", "강원 영동", (128.6, 37.0, 129.5, 38.6)),
    ("land", "충청", (126.2, 36.0, 128.2, 37.0)),
    ("land", "호남", (126.0, 34.3, 127.8, 36.0)),
    ("land", "영남", (127.8, 34.6, 129.6, 37.0)),
    ("land", "제주", (126.1, 33.1, 127.0, 33.6)),
    ("sea", "서해 중부", (124.0, 35.5, 126.2, 37.5)),
    ("sea", "서해 남부", (124.0, 33.5, 126.0, 35.5)),
    ("sea", "남해", (126.0, 33.0, 129.5, 34.4)),
    ("sea", "동해 중부", (129.5, 36.5, 131.2, 38.6)),
    ("sea", "동해 남부", (129.6, 35.0, 131.2, 36.5)),
]
WHOLE = (124.0, 33.0, 131.2, 43.0)              # 한반도 전역(지도 범위)
MOTION_BOX = (120.0, 31.0, 134.0, 44.0)         # 구름 이동을 잴 범위
COMPASS = ["북", "북북동", "북동", "동북동", "동", "동남동", "남동", "남남동",
           "남", "남남서", "남서", "서남서", "서", "서북서", "북서", "북북서"]


# ── 자료 받기 ──
def enabled():
    return settings.PLATFORM.get("LIVE_WEATHER", True)


def _fetch(url, params=None, timeout=40):
    full = f"{url}?{urllib.parse.urlencode(params)}" if params else url
    req = urllib.request.Request(full, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — 고정된 https 주소만 부른다
        return r.read()


def colormap():
    """색표: [(r,g,b)…], [℃…]. 하루 캐시."""
    data = cache.get("satrep:cmap")
    if data:
        return data
    xml = _fetch(COLORMAP_URL).decode("utf-8")
    rgb, temp, seen = [], [], set()
    for r, g, b, lo, hi in re.findall(
            r'rgb="(\d+),(\d+),(\d+)" transparent="false" sourceValue="[(\[]([^,]+),([^\])]+)[\])]"', xml):
        lo_v = None if "INF" in lo else float(lo)
        hi_v = None if "INF" in hi else float(hi)
        t = (lo_v + hi_v) / 2 if lo_v is not None and hi_v is not None else (hi_v if lo_v is None else lo_v)
        key = (int(r), int(g), int(b))
        # 아주 차가운 구간(-80~-71℃)도 회색인데, 따뜻한 회색 구간에 빠진 회색(예: 177)이 그쪽으로 읽히는 것을 막는다.
        # 그 구간의 구름은 주변이 빨강·분홍(-60~-81℃)으로 칠해져 대류운 판단에는 지장이 없다
        if key[0] == key[1] == key[2] and t is not None and t < -60:
            continue
        if key not in seen and t is not None:
            seen.add(key)
            rgb.append(key)
            temp.append(t)
    if len(rgb) < 50:
        raise ValueError("colormap parse failed")
    data = (rgb, temp)
    cache.set("satrep:cmap", data, 86400)
    return data


MAX_COLOR_DIST2 = 75   # 색표 색과의 거리² 가 이보다 크면(구름 경계에서 두 색이 섞인 화소) 온도를 믿지 않고 뺀다


def decode(png, cmap):
    """GIBS PNG → 밝기온도(℃) 배열. 자료 없는 칸과 색표에서 먼 섞인 색(경계 보간)은 NaN."""
    from PIL import Image

    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))
    h, w, _ = a.shape
    code = (a[..., 0].astype(np.int32) << 16) | (a[..., 1].astype(np.int32) << 8) | a[..., 2].astype(np.int32)
    uniq, inv = np.unique(code.ravel(), return_inverse=True)
    urgb = np.stack([(uniq >> 16) & 255, (uniq >> 8) & 255, uniq & 255], axis=1)
    keys = np.asarray(cmap[0], dtype=np.int32)
    temps = np.asarray(cmap[1], dtype=np.float32)
    dist = ((urgb[:, None, :] - keys[None, :, :]) ** 2).sum(-1)
    t_u = temps[dist.argmin(1)].copy()
    t_u[dist.min(1) > MAX_COLOR_DIST2] = np.nan
    t = t_u[inv].reshape(h, w)
    t[a[..., 3] == 0] = np.nan
    return t


def gibs_time(when):
    """영상 시각 → GIBS 시각 문자열(UTC, 10분 단위로 반올림)."""
    u = when.astimezone(dt_timezone.utc)
    u = (u + timedelta(minutes=5)).replace(second=0, microsecond=0)
    u = u.replace(minute=u.minute // 10 * 10)
    return u.strftime("%Y-%m-%dT%H:%M:%SZ")


def field(time_str, cmap):
    png = _fetch(WMS, {"SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0", "LAYERS": LAYER, "STYLES": "",
                       "CRS": "EPSG:4326", "BBOX": f"{S},{W},{N},{E}", "WIDTH": COLS, "HEIGHT": ROWS,
                       "FORMAT": "image/png", "TIME": time_str})
    t = decode(png, cmap)
    if np.isnan(t).mean() > 0.9:
        raise ValueError("no imagery at " + time_str)
    return t


# ── 계산 ──
def _box(t, box):
    w, s, e, n = box
    c0, c1 = int(round((w - W) / RES)), int(round((e - W) / RES))
    r0, r1 = int(round((N - n) / RES)), int(round((N - s) / RES))
    return t[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)]


def stats(t, box):
    v = _box(t, box)
    v = v[~np.isnan(v)]
    if v.size == 0:
        return None
    pct = lambda m: round(float(m.mean()) * 100)  # noqa: E731
    return {"cloud": pct(v < CLOUD), "mid": pct(v < MID), "high": pct(v < HIGH), "deep": round(float((v < DEEP).mean()) * 100, 1),
            "min": round(float(v.min()), 1), "median": round(float(np.median(v)), 1)}


def category(cloud):
    return "맑음" if cloud < 20 else "구름조금" if cloud < 50 else "구름많음" if cloud < 80 else "흐림"


def motion(t_prev, t_now, hours):
    """위상상관으로 구름대의 대략적인 이동(진행 방향°, kt, 신뢰 z점수)을 잰다."""
    a = np.nan_to_num(np.clip(-_box(t_prev, MOTION_BOX), -5, 60), nan=0.0)
    b = np.nan_to_num(np.clip(-_box(t_now, MOTION_BOX), -5, 60), nan=0.0)
    h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
    a, b = a[:h, :w], b[:h, :w]
    win = np.outer(np.hanning(h), np.hanning(w))
    fa, fb = np.fft.fft2((a - a.mean()) * win), np.fft.fft2((b - b.mean()) * win)
    r = fb * np.conj(fa)
    r = np.real(np.fft.ifft2(r / (np.abs(r) + 1e-9)))
    dy, dx = np.unravel_index(int(np.argmax(r)), r.shape)
    dy, dx = (dy - h if dy > h // 2 else dy), (dx - w if dx > w // 2 else dx)
    z = float((r.max() - r.mean()) / (r.std() + 1e-12))
    lat0 = (MOTION_BOX[1] + MOTION_BOX[3]) / 2
    east_km = dx * RES * 111.32 * math.cos(math.radians(lat0))
    north_km = -dy * RES * 110.57
    km = math.hypot(east_km, north_km)
    kt = km / hours / 1.852
    bearing = (math.degrees(math.atan2(east_km, north_km)) + 360) % 360
    return {"dir_deg": round(bearing), "dir": COMPASS[int((bearing + 11.25) // 22.5) % 16], "kt": round(kt),
            "z": round(z, 1), "reliable": z >= 8 and kt <= 150 and km >= 5}   # 상층 제트 구간은 100kt 안팎도 흔하다


def _names(rows, key, cond, limit=3):
    picked = [r for r in rows if r[key] is not None and cond(r)]
    return [r["name"] for r in picked][:limit]


def compose(when_kst, rows, whole, trend, move):
    """계산값으로 개황 문장과 작전 참고를 만든다."""
    cloudy = sorted([r for r in rows if r["kind"] == "land"], key=lambda r: -r["cloud"])
    clear = [r["name"] for r in sorted(rows, key=lambda r: r["cloud"]) if r["kind"] == "land" and r["cloud"] < 30][:3]
    lines = [f"{when_kst:%m월 %d일 %H:%M} 기준 한반도 전역 운량은 약 {whole['cloud']}%로 '{category(whole['cloud'])}'입니다."]
    top = [r["name"] for r in cloudy if r["cloud"] >= 60][:3]
    thick = sorted([r for r in rows if r["mid"] >= 50], key=lambda r: -r["mid"])[:3]
    if whole["cloud"] >= 85:
        least = sorted(rows, key=lambda r: r["cloud"])[:2]
        lines.append("대부분 지역이 구름에 덮여 있고, 상대적으로 구름이 적은 곳은 "
                     + ", ".join(f"{r['name']}({r['cloud']}%)" for r in least) + "입니다.")
    elif top and clear:
        lines.append(f"{', '.join(top)}에 구름이 많고, {', '.join(clear)}은(는) 비교적 맑습니다.")
    elif top:
        lines.append(f"{', '.join(top)}에 구름이 많습니다.")
    elif clear:
        lines.append(f"{', '.join(clear)}을(를) 비롯해 대체로 구름이 적습니다.")
    if thick:
        lines.append("중·상층운(-20℃ 미만)은 " + ", ".join(f"{r['name']}({r['mid']}%)" for r in thick)
                     + "에 두껍게 분포합니다.")
    coldest = min(rows, key=lambda r: r["min"])
    if coldest["min"] < HIGH:
        lines.append(f"구름꼭대기가 가장 차가운 곳은 {coldest['name']}({coldest['min']:.0f}℃)입니다.")
    if trend is not None:
        d = trend["whole"]
        if abs(d) >= 5:
            lines.append(f"지난 3시간 동안 전역 운량이 {abs(d)}%p {'늘었' if d > 0 else '줄었'}습니다.")
        else:
            lines.append("지난 3시간 동안 전역 운량은 큰 변화가 없습니다.")
    if move and move["reliable"]:
        lines.append(f"구름대는 {move['dir']}쪽으로 약 {move['kt']}kt로 움직이고 있습니다.")
    notes = []
    deep = _names(rows, "deep", lambda r: r["deep"] >= 1.0, 4)
    if deep:
        notes.append(f"{', '.join(deep)}: 구름꼭대기 -50℃ 이하의 발달한 대류운이 보입니다. 뇌우·난류·착빙 가능성에 유의하십시오.")
    if whole["high"] >= 40:
        notes.append("상층운이 넓게 덮여 있어 광학 정찰·관측에 제한이 있을 수 있습니다.")
    if trend is not None:
        rising = [n for n, d in trend["regions"].items() if d >= 20][:4]
        if rising:
            notes.append(f"{', '.join(rising)}: 3시간 사이 운량이 20%p 이상 늘었습니다. 이후 실황 변화를 주시하십시오.")
    if clear:
        notes.append(f"{', '.join(clear)} 등 맑은 지역은 밤사이 복사냉각으로 안개가 낄 수 있으니 새벽 시정을 확인하십시오.")
    notes.append("적외 영상은 낮은 구름과 안개를 잘 잡지 못합니다. 운고·시정은 지상 관측(METAR·AMOS)으로 확인하십시오.")
    return " ".join(lines), notes


def report(when):
    """영상 시각(aware datetime) 하나의 분석 보고서(dict). 실패하면 available=False."""
    t_now = gibs_time(when)
    key = f"satrep:{VERSION}:{t_now}"
    cached = cache.get(key)
    if cached:
        return cached
    base = {"available": False, "time_utc": t_now,
            "time_kst": timezone.localtime(when, KST).strftime("%m-%d %H:%M"), "errors": []}
    if not enabled():
        base["errors"].append("인터넷 조회 꺼짐(LIVE_WEATHER=0)")
        return base
    try:
        cmap = colormap()
        now = field(t_now, cmap)
    except Exception as exc:  # noqa: BLE001 — 외부 서비스 실패는 화면에 알린다
        log.warning("satellite report: %s", exc)
        base["errors"].append("위성 분석 자료(NASA GIBS)를 불러오지 못했습니다.")
        return base
    rows = []
    for kind, name, box in REGIONS:
        st = stats(now, box)
        if st:
            rows.append({"kind": kind, "name": name, **st, "category": category(st["cloud"])})
    whole = stats(now, WHOLE)
    trend = move = move3 = None
    try:
        prev3 = field(gibs_time(when - timedelta(hours=3)), cmap)
        move3 = motion(prev3, now, 3.0)
        w3 = stats(prev3, WHOLE)
        trend = {"whole": whole["cloud"] - w3["cloud"], "regions": {}}
        for r in rows:
            st = stats(prev3, dict((n, b) for _, n, b in REGIONS)[r["name"]])
            r["delta3h"] = r["cloud"] - st["cloud"] if st else None
            if r["delta3h"] is not None:
                trend["regions"][r["name"]] = r["delta3h"]
    except Exception as exc:  # noqa: BLE001
        log.info("satellite report trend skipped: %s", exc)
    try:
        prev1 = field(gibs_time(when - timedelta(hours=1)), cmap)
        move = motion(prev1, now, 1.0)
    except Exception as exc:  # noqa: BLE001
        log.info("satellite report motion skipped: %s", exc)
    # 1시간 변화와 3시간 변화의 이동 방향이 60° 넘게 다르면 믿지 않는다(구름이 생기고 사라지며 생긴 착시일 수 있다)
    if move and move3:
        diff = abs((move["dir_deg"] - move3["dir_deg"] + 180) % 360 - 180)
        speed_ok = abs(move["kt"] - move3["kt"]) <= max(15, 0.5 * max(move["kt"], move3["kt"]))
        move["reliable"] = move["reliable"] and move3["reliable"] and diff <= 60 and speed_ok
        move["check_3h"] = {"dir": move3["dir"], "kt": move3["kt"], "diff_deg": round(diff)}
    when_kst = timezone.localtime(when, KST)
    summary, notes = compose(when_kst, rows, whole, trend, move)
    out = {**base, "available": True, "summary": summary, "whole": {**whole, "category": category(whole["cloud"])},
           "regions": rows, "trend": trend is not None, "motion": move, "notes": notes,
           "source": "NASA GIBS · Himawari-9 AHI 적외(Band 13, 10.4µm) 밝기온도",
           "thresholds": "구름 0℃ 미만 · 상층운 -35℃ 미만 · 대류운 -50℃ 미만"}
    cache.set(key, out, 6 * 3600)
    return out
