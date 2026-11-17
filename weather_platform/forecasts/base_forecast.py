"""기지예보: 기지별 수치예보(KIM) 지점값을 예보관이 쓰는 개황 문구·일출월출·강수예보·중기 일별예보로 요약한다.

KST 날짜 단위로 요약하며, 시간별 값은 가장 최근 발표 회차(issue_time)의 것을 쓴다. 모든 문구는 규칙 기반(결정적)이다.
"""
import math
from datetime import timedelta
from functools import lru_cache
from statistics import mean

from django.utils import timezone

from operations.astro import moon_info, sun_table

from .models import ForecastPoint

WEEK = "월화수목금토일"
HOUR = timedelta(hours=1)
WET_MM = 0.1  # 강수로 보는 시간당 강수량


def _hhmm(dt):
    return f"{timezone.localtime(dt):%H:%M}" if dt else "-"


def _day_label(d):
    return f"{d.month}월 {d.day}일({WEEK[d.weekday()]})"


# ── 문구 만들기 ──────────────────────────────────────
def _circ_mean_dir(pts):
    pairs = [(p.wind_dir, max(p.wind_speed_kt or 0, 0.5)) for p in pts if p.wind_dir is not None]
    if not pairs:
        return None
    x = sum(w * math.sin(math.radians(d)) for d, w in pairs)
    y = sum(w * math.cos(math.radians(d)) for d, w in pairs)
    deg = round((math.degrees(math.atan2(x, y)) % 360) / 10) * 10 % 360
    return deg or 360


def phase_split(vals, thresh, window=3):
    """값 열에서 앞 구간 평균과 thresh 이상 다른 상태가 window 시간 이어지기 시작하는 첫 위치(없으면 None)."""
    for i in range(2, len(vals) - window + 1):
        ref = mean(vals[:i])
        if all(abs(v - ref) >= thresh for v in vals[i:i + window]):
            return i
    return None


DIRS = ["북", "북북동", "북동", "동북동", "동", "동남동", "남동", "남남동", "남", "남남서", "남서", "서남서", "서", "서북서", "북서", "북북서"]


def dir_name(deg):
    return "-" if deg is None else DIRS[round((deg % 360) / 22.5) % 16]


def class_runs(classes, min_len=2, max_runs=4):
    """등급 열을 연속 구간 [(시작, 끝)) 로 나눈다. 너무 짧은 구간(<min_len)은 앞 구간에 합치고,
    max_runs 개를 넘으면 가장 짧은 구간부터 이웃에 합친다."""
    runs = []
    for i, c in enumerate(classes):
        if runs and runs[-1][0] == c:
            runs[-1][2] = i + 1
        else:
            runs.append([c, i, i + 1])
    merged = []
    for r in runs:
        if merged and (r[2] - r[1] < min_len or merged[-1][0] == r[0]):
            merged[-1][2] = r[2]
        else:
            merged.append(r)
    while len(merged) > max_runs:
        i = min(range(len(merged)), key=lambda k: merged[k][2] - merged[k][1])
        if i > 0:
            merged[i - 1][2] = merged[i][2]
        else:
            merged[1][1] = merged[0][1]
        merged.pop(i)
    return [(a, b) for _, a, b in merged]


def _gust(p):
    return max(p.gust_kt or 0, p.wind_speed_kt or 0)


def _range(lo, hi, fmt="{:g}", tol=0):
    lo, hi = round(lo), round(hi)
    return fmt.format(hi) if hi - lo <= tol else f"{fmt.format(lo)}~{fmt.format(hi)}"


def wind_summary(pts):
    """'120 10/15' 형식(풍향 풍속/돌풍). 풍속이 크게 바뀌면 '→(12시) 10/20~25' 를 덧붙인다."""
    pts = [p for p in pts if p.wind_speed_kt is not None]
    if not pts:
        return {"text": "-", "kts": "-", "dir": None, "rot": None, "name": "-"}
    cut = phase_split([_gust(p) for p in pts], 7)
    parts = [pts[:cut], pts[cut:]] if cut else [pts]

    def seg(ps):
        s = round(mean(p.wind_speed_kt for p in ps))
        g = [_gust(p) for p in ps]
        return _circ_mean_dir(ps), f"{s:02d}/{_range(max(min(g), s), max(g), '{:02d}', tol=3)}"

    d0, t0 = seg(parts[0])
    text = f"{d0:03d} {t0}" if d0 else t0
    kts = t0 + "KTS"
    if cut:
        d1, t1 = seg(parts[1])
        hh = timezone.localtime(pts[cut].valid_time).hour
        text += f" →({hh}시) " + (f"{d1:03d} " if d0 and d1 and abs((d1 - d0 + 180) % 360 - 180) >= 45 else "") + t1
        kts += f" → {t1}KTS"
    return {"text": text, "kts": kts, "dir": d0, "rot": (d0 + 180) % 360 if d0 else None, "name": dir_name(d0)}


def _wx_code(pts):
    skies = " ".join(p.sky or "" for p in pts)
    codes = []
    if "FG" in skies:
        codes.append("FG")
    elif "BR" in skies:
        codes.append("BR")
    if "RA" in skies:
        codes.append("RA")
    if "SN" in skies:
        codes.append("SN")
    return "".join(codes)


def vis_summary(pts):
    """시정(km) 범위와 현천: '7 →(17시) 2~4FG'."""
    pts = [p for p in pts if p.visibility_m is not None]
    if not pts:
        return "-"
    km = [min(p.visibility_m, 10000) / 1000 for p in pts]

    def seg(ps, ks):
        lo, hi = min(ks), max(ks)
        txt = "10+" if lo >= 9.95 else (f"{lo:.1f}".rstrip("0").rstrip(".") if hi - lo < 0.5
                                         else f"{lo:.0f}~{hi:.0f}" if hi < 9.95 else f"{lo:.0f}~10+")
        return txt + _wx_code(ps)

    runs = class_runs([0 if k >= 8 else 1 if k >= 3 else 2 for k in km])
    text = seg(pts[runs[0][0]:runs[0][1]], km[runs[0][0]:runs[0][1]])
    for a, b in runs[1:]:
        text += f" →({timezone.localtime(pts[a].valid_time).hour}시) " + seg(pts[a:b], km[a:b])
    return text


def cloud_summary(pts):
    """운고(100ft 단위)와 강수 부호: 'BKN 20~30 T.LRA(80%)'."""
    low = [p.ceiling_ft for p in pts if p.ceiling_ft and p.ceiling_ft < 20000]
    text = "SKC" if not low else "BKN " + _range(min(low) / 100, max(low) / 100)
    wet = [p for p in pts if (p.precip_mm or 0) >= WET_MM]
    if wet:
        peak = max(p.precip_mm for p in wet)
        inten = "L" if peak < 2.5 else "M" if peak < 7.6 else "H"
        text += f" T.{inten}RA({max(p.pop or 0 for p in wet)}%)"
    return text


# ── 하늘상태 아이콘 키 ───────────────────────────────
def _sky(p):
    from core.views import sky_key
    return sky_key(p.sky)


def am_pm_sky(pts):
    from core.views import SKY_LABEL, SKY_RANK
    out = {}
    for half, test in (("am", lambda h: h < 12), ("pm", lambda h: h >= 12)):
        keys = [_sky(p) for p in pts if test(timezone.localtime(p.valid_time).hour)]
        k = max(keys, key=lambda x: SKY_RANK[x]) if keys else None
        out[half] = {"key": k, "label": SKY_LABEL[k] if k else "-"}
    if out["am"]["key"] is None:
        out["am"] = dict(out["pm"])
    if out["pm"]["key"] is None:
        out["pm"] = dict(out["am"])
    return out


# ── 해·달 ────────────────────────────────────────────
@lru_cache(maxsize=512)
def _sun_row(lat, lon, d):
    return sun_table(lat, lon, d.year, d.month)[d.day - 1]


@lru_cache(maxsize=512)
def _moon(lat, lon, d):
    return moon_info(d, lat, lon)


def moon_path(illum_pct, waxing, r=10.0):
    """달 모양 SVG 경로(밝은 부분). 차오르는 달은 오른쪽이, 기우는 달은 왼쪽이 밝다(북반구)."""
    k = illum_pct / 100
    rx = abs(1 - 2 * k) * r
    if k <= 0.01:
        return "", False
    if k >= 0.99:
        return f"M0 {-r}A{r} {r} 0 1 1 0 {r}A{r} {r} 0 1 1 0 {-r}Z", False
    sweep = 1 if k > 0.5 else 0
    return f"M0 {-r}A{r} {r} 0 0 1 0 {r}A{rx:.2f} {r} 0 0 {sweep} 0 {-r}Z", not waxing


def sun_moon(station, d):
    sun, moon = _sun_row(station.lat, station.lon, d), _moon(station.lat, station.lon, d)
    path, flip = moon_path(moon["illum"], moon["waxing"])
    mset = moon["set"]
    return {
        "sunrise": _hhmm(sun["sunrise"]), "sunset": _hhmm(sun["sunset"]),
        "bmnt": _hhmm(sun["bmnt"]), "eent": _hhmm(sun["eent"]),
        "moonrise": _hhmm(moon["rise"]), "moonset": _hhmm(mset),
        "moonset_next": bool(mset and timezone.localtime(mset).date() > d),
        "illum": moon["illum"], "moon_path": path, "moon_flip": flip,
    }


# ── 강수예보 ─────────────────────────────────────────
BANDS = [(1, "TRACE"), (3, "1~3mm/h"), (6, "3~6mm/h"), (float("inf"), "6mm/h 이상")]


def _band(mm):
    return next(i for i, (hi, _) in enumerate(BANDS) if mm < hi)


def precip_events(pts):
    """강수 지속 구간 [{start,end,total,peak,hours,detail}] — 1시간 이내 간격은 한 구간으로 본다."""
    events, cur = [], None
    for p in pts:
        if (p.precip_mm or 0) < WET_MM:
            continue
        if cur and p.valid_time - cur["last"] <= 2 * HOUR:
            cur["pts"].append(p)
            cur["last"] = p.valid_time
        else:
            cur = {"pts": [p], "last": p.valid_time}
            events.append(cur)
    out = []
    for e in events:
        ps = e["pts"]
        runs, run = [], [ps[0]]
        for p in ps[1:]:
            if _band(p.precip_mm) == _band(run[-1].precip_mm):
                run.append(p)
            else:
                runs.append(run)
                run = [p]
        runs.append(run)
        detail = ", ".join(
            f"({timezone.localtime(r[0].valid_time).hour}~{timezone.localtime(r[-1].valid_time + HOUR).hour % 24 or 24}시) "
            f"{BANDS[_band(r[0].precip_mm)][1]}" for r in runs)
        out.append({"start": ps[0].valid_time, "end": ps[-1].valid_time + HOUR,
                    "total": round(sum(p.precip_mm for p in ps), 1), "peak": max(p.precip_mm for p in ps),
                    "hours": len(ps), "detail": detail, "pop": max(p.pop or 0 for p in ps)})
    return out


def _fmt_dt(dt):
    lt = timezone.localtime(dt)
    return f"{lt.day}일 {lt:%H:%M}"


# ── 종합 ─────────────────────────────────────────────
def load_points(station, now):
    qs = ForecastPoint.objects.filter(station=station)
    issue = qs.order_by("-issue_time").values_list("issue_time", flat=True).first()
    if issue is None:
        return None, []
    day0 = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return issue, list(qs.filter(issue_time=issue, valid_time__gte=day0).order_by("valid_time"))


def summarize(station, now=None, detail_days=2, outlook_days=5):
    now = now or timezone.now()
    today = timezone.localdate(now)
    issue, pts = load_points(station, now)
    result = {"station": station, "has_data": bool(pts), "issue": issue, "days": [], "outlook": [], "events": []}
    if not pts:
        return result
    result["issue_label"] = f"{timezone.localtime(issue):%m월 %d일 %H시 %M분}"
    by_day = {}
    for p in pts:
        by_day.setdefault(timezone.localtime(p.valid_time).date(), []).append(p)

    def card(d):
        ps = by_day.get(d, [])
        temps = [p.temperature_c for p in ps if p.temperature_c is not None]
        wind = wind_summary(ps)
        wmax = max((_gust(p) for p in ps), default=None)
        base = {"date": d, "label": _day_label(d), "rel": {0: "오늘", 1: "내일", 2: "모레"}.get((d - today).days, ""),
                "hours": len(ps), "tmin": min(temps) if temps else None, "tmax": max(temps) if temps else None,
                "wind": wind, "vis": vis_summary(ps), "cloud": cloud_summary(ps), "sky": am_pm_sky(ps) if ps else None,
                "pop": max((p.pop or 0 for p in ps), default=None), "wmax": wmax,
                "vis_min": min((p.visibility_m for p in ps if p.visibility_m is not None), default=None),
                "sunmoon": sun_moon(station, d)}
        return base

    for i in range(detail_days):
        result["days"].append(card(today + timedelta(days=i)))
    for i in range(detail_days, detail_days + outlook_days):
        d = today + timedelta(days=i)
        if d in by_day:
            result["outlook"].append(card(d))
        else:
            result["outlook"].append({"date": d, "label": _day_label(d), "hours": 0, "sunmoon": sun_moon(station, d),
                                      "rel": "", "sky": None, "wind": None, "vis": "-", "cloud": "-", "tmin": None,
                                      "tmax": None, "pop": None, "wmax": None, "vis_min": None})
    limit = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=detail_days)
    result["events"] = [dict(e, start_label=_fmt_dt(e["start"]), end_label=_fmt_dt(e["end"]))
                        for e in precip_events(pts) if e["start"] < limit]
    return result
