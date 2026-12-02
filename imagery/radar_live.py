"""레이다 (기상관측실황 › 레이다): 인터넷 합성 레이더 영상과 레이다영상 분석 보고서.

- 자료: RainViewer 합성 레이더(최근 2시간, 10분 간격). 무료 API 타일은 'Universal Blue' 색표로만 오며,
  색 하나가 dBZ 하나에 정확히 대응한다(RainViewer 공식 색표 표). 메르카토르 타일(z7)을 받아 경위도 격자로 다시 맞춘다.
- 영상: 서버에서 한 장(PNG, 경위도 격자)으로 이어 붙여 화면 지도에 겹친다.
- 보고서: 지역별 에코 면적(10dBZ 이상 = 강수 에코)·강한 에코(30/40dBZ 이상)·최대 반사도·환산 강수강도,
  1시간 변화, 에코 이동(위상상관). 문장은 계산값으로 조립한다(생성형 AI 를 쓰지 않는다).
- 관측 범위: 남한과 주변 해역. 북한 북동부·동해 북부는 범위 밖이라 보고서에서 다루지 않는다.
- 인터넷 조회(settings.PLATFORM["LIVE_WEATHER"])가 꺼져 있거나 실패하면 available=False.
"""
import io
import json
import logging
import math
import urllib.request
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from pathlib import Path

import numpy as np
from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)

MAPS_URL = "https://api.rainviewer.com/public/weather-maps.json"
HEADERS = {"User-Agent": "weather-platform/1.0 (demo)"}
ZOOM = 7
BBOX = (123.5, 32.5, 131.5, 39.5)        # 서, 남, 동, 북 (남한 + 주변 해역)
RES = 0.01                                # 경위도 격자 한 칸(약 1km)
COLS = int(round((BBOX[2] - BBOX[0]) / RES))
ROWS = int(round((BBOX[3] - BBOX[1]) / RES))
ECHO, MOD, STRONG = 10.0, 30.0, 40.0      # dBZ 기준: 강수 에코 · 다소 강한 비 · 강한 비/대류
KST = dt_timezone(timedelta(hours=9))
VERSION = "v4"
# 시연 레이더 저장 영상: k00(최신) … k12(2시간 전). save_imagery_samples 로 만든다. 있으면 그리지 않고 바로 보낸다
DEMO_STORE = Path(settings.BASE_DIR) / "imagery" / "sample_data" / "radar_demo"
DEMO_FRAMES = 13

# RainViewer 'Universal Blue' 색표 (dBZ → RGBA). https://www.rainviewer.com/files/rainviewer_api_colors_table.csv
UNIVERSAL_BLUE = {
    -10: "63615914", -9: "66635a19", -8: "69665c1e", -7: "6c685d24", -6: "6f6b5f29", -5: "726e612e", -4: "75706234",
    -3: "78736439", -2: "7c75653e", -1: "7f786744", 0: "827b6949", 1: "857d6a4e", 2: "88806c54", 3: "8b826d59",
    4: "8e856f5e", 5: "92887164", 6: "9e93756e", 7: "aa9e7978", 8: "b6a97e82", 9: "c2b4828c", 10: "cec08796",
    11: "d2c48ba0", 12: "d6c88faa", 13: "dacc93b4", 14: "ded097be", 15: "e2d49bc8", 16: "6cd1ebff", 17: "51c5e8ff",
    18: "36bae5ff", 19: "1baee2ff", 20: "00a3e0ff", 21: "009ad5ff", 22: "0091caff", 23: "0088bfff", 24: "0080b4ff",
    25: "0077aaff", 26: "006e9fff", 27: "006594ff", 28: "005c89ff", 29: "00537eff", 30: "004a74ff", 31: "00ad42ff",
    32: "00a03cff", 33: "009435ff", 34: "00872fff", 35: "007b29ff", 36: "006e22ff", 37: "00621cff", 38: "005616ff",
    39: "004a0fff", 40: "ffee00ff", 41: "ffde00ff", 42: "ffcd00ff", 43: "ffbd00ff", 44: "ffad00ff", 45: "ff9c00ff",
    46: "f23600ff", 47: "e62800ff", 48: "d91b00ff", 49: "cd0d00ff", 50: "c10000ff",
}

# 보고서 지역 (남한·주변 해역). 위성 보고서와 같은 이름을 쓴다
REGIONS = [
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
WHOLE = (124.0, 33.0, 131.2, 38.6)
COMPASS = ["북", "북북동", "북동", "동북동", "동", "동남동", "남동", "남남동",
           "남", "남남서", "남서", "서남서", "서", "서북서", "북서", "북북서"]


def enabled():
    return settings.PLATFORM.get("LIVE_WEATHER", True)


def demo():
    """시연용 가상 집중호우(core/demo_severe.py)가 켜져 있으면 인터넷 레이더 대신 그 영상·분석을 쓴다."""
    from core import demo_severe

    return demo_severe.enabled()


def available():
    return demo() or enabled()


def _fetch(url, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — 고정된 https 주소만 부른다
        return r.read()


def _demo_frames():
    """시연 프레임: 최근 2시간, 10분 간격 13장 (오래된 것 → 최신)."""
    now = int(datetime.now(KST).timestamp()) // 600 * 600
    return [{"ts": now - 600 * k, "path": "demo", "host": "", "demo": True,
             "time_kst": datetime.fromtimestamp(now - 600 * k, KST).strftime("%m-%d %H:%M")} for k in range(12, -1, -1)]


def frames():
    """최근 레이더 프레임 목록 [{ts, path, time_kst}] (오래된 것 → 최신). 5분 캐시. 시연이 켜져 있으면 가상 집중호우 프레임."""
    if demo():
        return _demo_frames()
    data = cache.get("radar:maps")
    if data is None:
        data = json.loads(_fetch(MAPS_URL))
        cache.set("radar:maps", data, 300)
    out = []
    for f in (data.get("radar") or {}).get("past") or []:
        out.append({"ts": int(f["time"]), "path": f["path"], "host": data["host"],
                    "time_kst": datetime.fromtimestamp(f["time"], KST).strftime("%m-%d %H:%M")})
    return out


def _frame(ts):
    return next((f for f in frames() if f["ts"] == int(ts)), None)


def demo_frame(ts):
    """시연 프레임: 화면을 연 뒤 시간이 흘러 목록에서 빠진 시각도 가장 가까운 시연 프레임으로 맞춘다(빈 화면 방지)."""
    fl = _demo_frames()
    return min(fl, key=lambda f: abs(f["ts"] - int(ts)))


# ── 메르카토르 타일 → 경위도 격자 ──
def _lut():
    keys = np.array([int(v, 16) for v in UNIVERSAL_BLUE.values()], dtype=np.int64)
    vals = np.array(list(UNIVERSAL_BLUE.keys()), dtype=np.float32)
    order = np.argsort(keys)
    return keys[order], vals[order]


def _world_px(lon, lat):
    n = 256 * 2 ** ZOOM
    x = (lon + 180) / 360 * n
    y = (1 - np.log(np.tan(np.radians(lat)) + 1 / np.cos(np.radians(lat))) / math.pi) / 2 * n
    return x, y


def dbz_grid(frame):
    """프레임 하나 → dBZ 격자(ROWS×COLS, 북→남). 에코 없는 칸은 NaN. 1시간 캐시."""
    from PIL import Image

    key = f"radar:grid:{VERSION}:{'demo:' if frame.get('demo') else ''}{frame['ts']}"
    raw = cache.get(key)
    if raw is not None:
        return np.frombuffer(raw, dtype=np.float32).reshape(ROWS, COLS).copy()
    lons = BBOX[0] + (np.arange(COLS) + 0.5) * RES
    lats = BBOX[3] - (np.arange(ROWS) + 0.5) * RES
    if frame.get("demo"):
        grid = _demo_grid(frame, lons, lats)
        cache.set(key, grid.tobytes(), 3600)
        return grid
    wx, _ = _world_px(lons, np.full_like(lons, 35.0))
    _, wy = _world_px(np.full_like(lats, 127.0), lats)
    tx0, tx1 = int(wx.min() // 256), int(wx.max() // 256)
    ty0, ty1 = int(wy.min() // 256), int(wy.max() // 256)
    from concurrent.futures import ThreadPoolExecutor

    mosaic = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256, 4), dtype=np.uint8)
    jobs = [(tx, ty) for tx in range(tx0, tx1 + 1) for ty in range(ty0, ty1 + 1)]
    url = lambda tx, ty: f"{frame['host']}{frame['path']}/256/{ZOOM}/{tx}/{ty}/2/0_0.png"  # noqa: E731
    with ThreadPoolExecutor(max_workers=8) as pool:                       # 타일 16장을 동시에 받는다
        tiles = list(pool.map(lambda j: _fetch(url(*j)), jobs))
    for (tx, ty), data in zip(jobs, tiles):
        tile = np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"))
        mosaic[(ty - ty0) * 256:(ty - ty0 + 1) * 256, (tx - tx0) * 256:(tx - tx0 + 1) * 256] = tile
    cols = np.clip((wx - tx0 * 256).astype(int), 0, mosaic.shape[1] - 1)
    rows = np.clip((wy - ty0 * 256).astype(int), 0, mosaic.shape[0] - 1)
    px = mosaic[rows][:, cols]                                   # ROWS×COLS×4 (최근접)
    code = ((px[..., 0].astype(np.int64) << 24) | (px[..., 1].astype(np.int64) << 16)
            | (px[..., 2].astype(np.int64) << 8) | px[..., 3].astype(np.int64))
    keys, vals = _lut()
    idx = np.clip(np.searchsorted(keys, code), 0, len(keys) - 1)
    grid = np.where(keys[idx] == code, vals[idx], np.nan).astype(np.float32)
    cache.set(key, grid.tobytes(), 3600)
    return grid


def _demo_rate(frame, lons=None, lats=None):
    """시연 프레임의 강수강도(mm/h) 격자. 레이더 관측 범위 밖은 0."""
    from core import demo_severe

    if lons is None:
        lons = BBOX[0] + (np.arange(COLS) + 0.5) * RES
        lats = BBOX[3] - (np.arange(ROWS) + 0.5) * RES
    latest = max(f["ts"] for f in _demo_frames())
    lon2, lat2 = np.meshgrid(lons, lats)
    rate = demo_severe.rate_grid(lon2, lat2, (latest - frame["ts"]) / 3600)
    return np.where(demo_severe.coverage(lon2, lat2), rate, 0.0)


def _demo_grid(frame, lons, lats):
    """시연 집중호우 dBZ 격자: 강수강도(mm/h) → Z=200R^1.6 → dBZ 정수(색표 단계), 12dBZ 미만은 에코 없음(NaN)."""
    from core import demo_severe

    rate = _demo_rate(frame, lons, lats)
    with np.errstate(divide="ignore"):
        dbz = 10 * np.log10(200 * np.maximum(rate, 1e-6) ** 1.6)
    dbz = np.clip(np.floor(dbz), -10, 50)
    return np.where(dbz >= 12, dbz, np.nan).astype(np.float32)


def render_demo_png(frame):
    """시연 프레임을 그린다(강수강도 색표, 투명 바탕)."""
    from PIL import Image

    from core import demo_severe

    buf = io.BytesIO()
    Image.fromarray(demo_severe.colorize(_demo_rate(frame)), "RGBA").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def frame_png(frame):
    """화면에 겹칠 PNG (경위도 격자, 투명 바탕, Universal Blue 색). 1시간 캐시."""
    from PIL import Image

    key = f"radar:png:{VERSION}:{'demo:' if frame.get('demo') else ''}{frame['ts']}"
    png = cache.get(key)
    if png:
        return png
    if frame.get("demo"):                 # 시연: 기상청 실황 레이더처럼 강수강도(mm/h) 색표로 칠한다
        latest = max(f["ts"] for f in _demo_frames())
        k = min(DEMO_FRAMES - 1, max(0, round((latest - frame["ts"]) / 600)))
        stored = DEMO_STORE / f"k{k:02d}.png"
        png = stored.read_bytes() if stored.is_file() else render_demo_png(frame)
        cache.set(key, png, 3600)
        return png
    grid = dbz_grid(frame)
    rgba = np.zeros((ROWS, COLS, 4), dtype=np.uint8)
    for dbz, hexv in UNIVERSAL_BLUE.items():
        m = grid == dbz
        if m.any():
            v = int(hexv, 16)
            rgba[m] = [(v >> 24) & 255, (v >> 16) & 255, (v >> 8) & 255, v & 255]
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", optimize=True)
    png = buf.getvalue()
    cache.set(key, png, 3600)
    return png


# ── 분석 ──
def _box(g, box):
    w, s, e, n = box
    c0, c1 = int(round((w - BBOX[0]) / RES)), int(round((e - BBOX[0]) / RES))
    r0, r1 = int(round((BBOX[3] - n) / RES)), int(round((BBOX[3] - s) / RES))
    return g[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)]


def rain_rate(dbz):
    """Marshall-Palmer(Z=200R^1.6) 환산 강수강도(mm/h)."""
    return round((10 ** (dbz / 10) / 200) ** (1 / 1.6), 1)


def stats(g, box):
    v = _box(g, box)
    if v.size == 0:
        return None
    filled = np.nan_to_num(v, nan=-99.0)
    pct = lambda m: round(float(m.mean()) * 100, 1)  # noqa: E731
    mx = float(filled.max())
    return {"echo": pct(filled >= ECHO), "moderate": pct(filled >= MOD), "strong": pct(filled >= STRONG),
            "max": None if mx < -30 else round(mx), "rate": rain_rate(mx) if mx >= ECHO else 0.0}


def category(st):
    if st["strong"] >= 0.5:
        return "강한 에코"
    if st["moderate"] >= 1:
        return "다소 강한 에코"
    if st["echo"] >= 5:
        return "약한 비"
    if st["echo"] >= 0.5:
        return "약한 에코"
    return "에코 없음"


def motion(g_prev, g_now, hours):
    """에코의 대략적인 이동(진행 방향°, kt, 신뢰 z점수). 에코가 적으면 None."""
    a = np.clip(np.nan_to_num(g_prev, nan=0.0), 0, 60)
    b = np.clip(np.nan_to_num(g_now, nan=0.0), 0, 60)
    if (b >= ECHO).mean() < 0.003 or (a >= ECHO).mean() < 0.003:
        return None
    h, w = b.shape
    win = np.outer(np.hanning(h), np.hanning(w))
    fa, fb = np.fft.fft2((a - a.mean()) * win), np.fft.fft2((b - b.mean()) * win)
    r = fb * np.conj(fa)
    r = np.real(np.fft.ifft2(r / (np.abs(r) + 1e-9)))
    dy, dx = np.unravel_index(int(np.argmax(r)), r.shape)
    dy, dx = (dy - h if dy > h // 2 else dy), (dx - w if dx > w // 2 else dx)
    z = float((r.max() - r.mean()) / (r.std() + 1e-12))
    lat0 = (BBOX[1] + BBOX[3]) / 2
    east_km, north_km = dx * RES * 111.32 * math.cos(math.radians(lat0)), -dy * RES * 110.57
    km = math.hypot(east_km, north_km)
    kt = km / hours / 1.852
    bearing = (math.degrees(math.atan2(east_km, north_km)) + 360) % 360
    return {"dir_deg": round(bearing), "dir": COMPASS[int((bearing + 11.25) // 22.5) % 16], "kt": round(kt),
            "z": round(z, 1), "reliable": z >= 8 and kt <= 80 and km >= 3}


def compose(when_kst, rows, whole, delta1h, move):
    lines = []
    if whole["echo"] < 0.5:
        lines.append(f"{when_kst:%m월 %d일 %H:%M} 현재 레이더 관측 범위(남한·주변 해역)에 의미 있는 강수 에코가 거의 없습니다.")
    else:
        lines.append(f"{when_kst:%m월 %d일 %H:%M} 현재 남한·주변 해역의 강수 에코 면적은 약 {whole['echo']}%입니다.")
        wet = sorted([r for r in rows if r["echo"] >= 0.5], key=lambda r: -r["echo"])[:3]
        if wet:
            lines.append("에코는 " + ", ".join(f"{r['name']}({r['echo']}%)" for r in wet) + "에 주로 분포합니다.")
        top = max(rows, key=lambda r: (r["max"] if r["max"] is not None else -99))
        if top["max"] is not None and top["max"] >= ECHO:
            lines.append(f"가장 강한 에코는 {top['name']}의 {top['max']}dBZ(환산 강수강도 약 {top['rate']}mm/h)입니다.")
    if delta1h is not None and whole["echo"] >= 0.5:
        if abs(delta1h) >= 1:
            lines.append(f"지난 1시간 동안 에코 면적이 {abs(delta1h)}%p {'늘었' if delta1h > 0 else '줄었'}습니다.")
        else:
            lines.append("지난 1시간 동안 에코 면적은 큰 변화가 없습니다.")
    if move and move["reliable"]:
        lines.append(f"에코는 {move['dir']}쪽으로 약 {move['kt']}kt로 이동하고 있습니다.")
    notes = []
    strong = [r["name"] for r in rows if r["strong"] >= 0.5][:4]
    if strong:
        notes.append(f"{', '.join(strong)}: 40dBZ 이상의 강한 에코가 있습니다. 강한 비·뇌우·돌풍 가능성에 유의하고 비행 경로를 우회하십시오.")
    mod = [r["name"] for r in rows if r["moderate"] >= 1 and r["name"] not in strong][:4]
    if mod:
        notes.append(f"{', '.join(mod)}: 30dBZ 이상 에코가 있어 시정 저하와 활주로 젖음에 대비하십시오.")
    if whole["echo"] < 0.5:
        notes.append("강수 에코가 없어 레이더상 비행 제한 요소는 보이지 않습니다. 안개·낮은 구름은 레이더에 잡히지 않으므로 지상 관측을 함께 확인하십시오.")
    notes.append("10dBZ 미만의 약한 신호는 지형·해면 잡음이나 아주 약한 강수일 수 있습니다. 북한 북동부·동해 북부는 관측 범위 밖입니다.")
    return " ".join(lines), notes


def report(ts):
    """프레임(ts) 하나의 레이다영상 분석 보고서(dict)."""
    is_demo = demo()
    key = f"radar:report:{VERSION}:{'demo:' if is_demo else ''}{ts}"
    cached = cache.get(key)
    if cached:
        return cached
    base = {"available": False, "ts": int(ts), "errors": []}
    if not available():
        base["errors"].append("인터넷 조회 꺼짐(LIVE_WEATHER=0)")
        return base
    try:
        fl = frames()
        want = demo_frame(ts)["ts"] if is_demo else int(ts)
        idx = next(i for i, f in enumerate(fl) if f["ts"] == want)
        now = dbz_grid(fl[idx])
    except Exception as exc:  # noqa: BLE001 — 외부 서비스 실패는 화면에 알린다
        log.warning("radar report: %s", exc)
        base["errors"].append("레이더 자료(RainViewer)를 불러오지 못했습니다.")
        return base
    rows = []
    for kind, name, box in REGIONS:
        st = stats(now, box)
        if st:
            rows.append({"kind": kind, "name": name, **st, "category": category(st)})
    whole = stats(now, WHOLE)
    delta1h = move = None
    prev_idx = max(0, idx - 6)                       # 10분 간격 → 6장 전 = 1시간 전
    if prev_idx < idx:
        try:
            prev = dbz_grid(fl[prev_idx])
            hours = (fl[idx]["ts"] - fl[prev_idx]["ts"]) / 3600
            delta1h = round(whole["echo"] - stats(prev, WHOLE)["echo"], 1)
            for r in rows:
                st = stats(prev, dict((n, b) for _, n, b in REGIONS)[r["name"]])
                r["delta1h"] = round(r["echo"] - st["echo"], 1) if st else None
            move = motion(prev, now, hours)
        except Exception as exc:  # noqa: BLE001
            log.info("radar trend skipped: %s", exc)
    when_kst = datetime.fromtimestamp(int(ts), KST)
    summary, notes = compose(when_kst, rows, whole, delta1h, move)
    if is_demo:
        notes.insert(0, "시연(가상 집중호우) 영상으로 만든 보고서입니다. 실제 관측이 아닙니다.")
    out = {**base, "available": True, "time_kst": when_kst.strftime("%m-%d %H:%M"), "summary": summary,
           "whole": {**whole, "category": category(whole)}, "regions": rows, "trend": delta1h is not None,
           "delta1h": delta1h, "motion": move, "notes": notes,
           "source": "시연(가상 집중호우) 레이더 — 실제 관측 아님" if is_demo else "RainViewer 합성 레이더(Universal Blue 색표 → dBZ)",
           "demo": is_demo,
           "thresholds": "강수 에코 10dBZ 이상 · 다소 강한 에코 30dBZ 이상 · 강한 에코 40dBZ 이상 · 강수강도는 Z=200R^1.6 환산"}
    cache.set(key, out, 1800)
    return out
