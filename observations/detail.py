"""지점 관측·예보 상세 (관측 상황판 > 관측·예보 카드에서 진입).

현재 관측 · 작전영향 · 기지예보(TAF·천문·강수예보) · 일별 예보 · 시간별 예보(3시간/1시간)를 한 화면에 모은다.
'현재' 기준시각은 전체 관측 중 가장 최근 관측 시각이다(시연 데이터가 과거 시점이어도 화면이 비지 않도록).
"""
import math
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone

from django.utils import timezone
from django.utils.safestring import mark_safe

from core.dashboard import sky_of
from forecasts.models import ForecastKind, WeatherWarning, forecast_series, visible_forecasts
from operations import impact
from operations.astro import KST, ZENITH, _event
from operations.models import MissionProfile

from .models import Observation

SYNODIC = 29.530588853
NEW_MOON = datetime(2000, 1, 6, 18, 14, tzinfo=dt_timezone.utc)  # 기준 삭(朔)
COL_W = 62  # 시간별 예보 한 칸 폭(px) — 기온 선 그래프와 열을 맞춘다
WEEK = "월화수목금토일"


DIRS = "북 북북동 북동 동북동 동 동남동 남동 남남동 남 남남서 남서 서남서 서 서북서 북서 북북서".split()


def dir_name(deg):
    return "-" if deg is None else DIRS[round(deg / 22.5) % 16]


def kt_ms(kt):
    return round(kt * 0.5144, 1) if kt is not None else None


def icon_for(code, hour):
    """하늘 코드 → (한글, 아이콘). 밤(18~06시)에는 해 대신 달."""
    label, icon = sky_of(code)
    night = hour >= 18 or hour < 6
    if night and icon == "☀":
        icon = "🌙"
    elif night and icon in ("🌤", "⛅"):
        icon = "☁"
    return label, icon


def moon(day: date, sunrise):
    """월령·밝기·월출·월몰 근사 (월출은 하루 약 50분씩 늦어진다고 보고 일출에서 추정)."""
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=KST)
    age = ((noon - NEW_MOON).total_seconds() / 86400) % SYNODIC
    illum = round(100 * (1 - math.cos(2 * math.pi * age / SYNODIC)) / 2)
    if not sunrise:
        return {"age": round(age, 1), "illum": illum}
    rise = sunrise + timedelta(minutes=age * 50.47)
    set_ = rise + timedelta(hours=12, minutes=25)
    base = datetime(day.year, day.month, day.day, tzinfo=KST)
    return {"age": round(age, 1), "illum": illum,
            "rise": rise, "rise_plus": (rise.date() - day).days, "rise_t": rise.strftime("%H:%M"),
            "set": set_, "set_plus": (set_ - base).days, "set_t": set_.strftime("%H:%M")}


def astro(station, day):
    lat, lon = station.lat, station.lon
    sunrise = _event(day, lat, lon, ZENITH["official"], True)
    return {"sunrise": sunrise, "sunset": _event(day, lat, lon, ZENITH["official"], False),
            "bmnt": _event(day, lat, lon, ZENITH["nautical"], True), "eent": _event(day, lat, lon, ZENITH["nautical"], False),
            "moon": moon(day, sunrise)}


def rain_class(mm):
    if mm < 1:
        return "1mm/h 미만"
    if mm < 3:
        return "1~3mm/h"
    if mm < 6:
        return "3~6mm/h"
    return "6mm/h 이상"


def rain_events(points):
    """연속 강수 구간 → 시작·종료·총량·최대 강도·시간대별 강도."""
    events, cur = [], []
    for p in points + [None]:
        if p is not None and (p.precip_mm or 0) > 0:
            cur.append(p)
            continue
        if cur:
            segs = []
            for q in cur:
                cls = rain_class(q.precip_mm)
                h = timezone.localtime(q.valid_time).hour
                if segs and segs[-1][2] == cls:
                    segs[-1][1] = h + 1
                else:
                    segs.append([h, h + 1, cls])
            events.append({"start": cur[0].valid_time, "end": cur[-1].valid_time + timedelta(hours=1),
                           "total": round(sum(q.precip_mm for q in cur), 1), "max": max(q.precip_mm for q in cur),
                           "pop": max((q.pop or 0) for q in cur),
                           "segments": [f"({a:02d}~{b:02d}시) {c}" for a, b, c in segs]})
            cur = []
    return events


def temp_line(rows):
    """시간별 예보의 기온 선 그래프 (열 폭에 맞춘 SVG)."""
    vals = [r["temp"] for r in rows]
    known = [v for v in vals if v is not None]
    if len(known) < 2:
        return ""
    lo, hi = min(known), max(known)
    span = (hi - lo) or 1
    width, height, top, bottom = COL_W * len(rows), 64, 20, 8
    pts = [(COL_W * (i + .5), top + (height - top - bottom) * (hi - v) / span, v) for i, v in enumerate(vals) if v is not None]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in pts)
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" class="tl-dot"/>'
                   f'<text x="{x:.1f}" y="{y - 7:.1f}" text-anchor="middle" class="tl-val">{v:g}°</text>' for x, y, v in pts)
    return mark_safe(f'<svg class="temp-line" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
                     f'<polyline points="{line}" class="tl-path"/>{dots}</svg>')


def build(user, station, mission_id=None, step=3):
    obs_all = Observation.objects.order_by("-obs_time")
    latest_any = obs_all.first()
    ref = latest_any.obs_time if latest_any else timezone.now()
    ob = station.observations.order_by("-obs_time").first()

    missions = list(MissionProfile.objects.all())
    mission = next((m for m in missions if str(m.pk) == str(mission_id)), None) \
        or next((m for m in missions if m.name == "훈련비행"), None) or (missions[0] if missions else None)
    thresholds = impact.thresholds_for(mission, station) if mission else []

    def grade(values):
        if not mission:
            return impact.UNKNOWN
        return impact.evaluate(values, thresholds, station.runway_headings).grade

    today = timezone.localtime(ref).date()
    current = None
    if ob:
        h = timezone.localtime(ob.obs_time).hour
        label, icon = icon_for(" ".join(filter(None, [ob.weather, ob.clouds])), h)
        res = impact.evaluate(ob.as_values(), thresholds, station.runway_headings) if mission else None
        current = {"ob": ob, "sky": label, "icon": icon, "wind_ms": kt_ms(ob.wind_speed_kt),
                   "wind_name": dir_name(ob.wind_dir),
                   "age_h": round((ref - ob.obs_time).total_seconds() / 3600, 1),
                   "grade": res.grade if res else impact.UNKNOWN,
                   "grade_label": impact.LABEL[res.grade if res else impact.UNKNOWN],
                   "reasons": res.reasons if res else []}

    warnings = [w for w in WeatherWarning.objects.filter(active=True).prefetch_related("stations")
                if station in w.stations.all()]
    all_warn_count = WeatherWarning.objects.filter(active=True).count()
    taf = visible_forecasts(user).filter(kind=ForecastKind.TAF, station=station).first()

    points = forecast_series(station, ref - timedelta(minutes=30), ref + timedelta(hours=120))
    model = points[0].model if points else ""
    issue = points[0].issue_time if points else None

    # 일별 묶음
    by_day = {}
    for p in points:
        by_day.setdefault(timezone.localtime(p.valid_time).date(), []).append(p)
    days = []
    for i in range(5):
        day = today + timedelta(days=i)
        pts = by_day.get(day, [])
        entry = {"date": day, "wd": WEEK[day.weekday()], "rel": ["오늘", "내일", "모레"][i] if i < 3 else "",
                 "astro": astro(station, day), "has": bool(pts)}
        if pts:
            temps = [p.temperature_c for p in pts if p.temperature_c is not None]
            am = [p for p in pts if timezone.localtime(p.valid_time).hour < 12]
            pm = [p for p in pts if timezone.localtime(p.valid_time).hour >= 12]

            def half(ps, hour):
                if not ps:
                    return None
                code = " ".join(p.sky for p in ps)
                return icon_for(code, hour)

            vis = [p.visibility_m for p in pts if p.visibility_m is not None]
            cig = [p.ceiling_ft for p in pts if p.ceiling_ft]
            windiest = max(pts, key=lambda p: (p.gust_kt or p.wind_speed_kt or 0))
            grades = [grade(p.as_values()) for p in pts]
            worst = max(grades, key=impact.RANK.get)
            entry.update({
                "min": min(temps) if temps else None, "max": max(temps) if temps else None,
                "am": half(am, 9), "pm": half(pm, 15), "pop": max((p.pop or 0) for p in pts),
                "wind": f"{windiest.wind_dir or 0:03d} {windiest.wind_speed_kt or 0:02.0f}"
                        + (f"G{windiest.gust_kt:.0f}" if windiest.gust_kt else "") + "kt",
                "vis_min": min(vis) if vis else None, "cig_min": min(cig) if cig else None,
                "grade": worst, "grade_label": impact.LABEL[worst],
                "from": timezone.localtime(pts[0].valid_time), "to": timezone.localtime(pts[-1].valid_time),
            })
        days.append(entry)

    # 시간별 예보
    step = 1 if str(step) == "1" else 3
    hourly, prev_day = [], None
    for p in points:
        lt = timezone.localtime(p.valid_time)
        if lt.hour % step:
            continue
        label, icon = icon_for(p.sky, lt.hour)
        g = grade(p.as_values())
        hourly.append({
            "time": lt, "new_day": lt.date() != prev_day, "hour": f"{lt.hour:02d}시", "sky": label, "icon": icon,
            "temp": p.temperature_c, "pop": p.pop, "precip": p.precip_mm,
            "wind_dir": p.wind_dir, "wind_kt": p.wind_speed_kt, "gust": p.gust_kt, "wind_ms": kt_ms(p.wind_speed_kt),
            "arrow": ((p.wind_dir or 0) + 180) % 360,
            "vis_km": None if p.visibility_m is None else ("10+" if p.visibility_m >= 10000 else f"{p.visibility_m / 1000:.1f}".rstrip("0").rstrip(".")),
            "cig": p.ceiling_ft, "grade": g, "grade_label": impact.LABEL[g],
        })
        prev_day = lt.date()

    return {
        "station": station, "ref": ref, "current": current, "astro_today": astro(station, today),
        "mission": mission, "missions": missions, "warnings": warnings, "all_warn_count": all_warn_count,
        "taf": taf, "model": model, "issue": issue,
        "days": days, "fc_days": [d for d in days[:2] if d["has"]],
        "rain": rain_events([p for p in points if p.valid_time <= ref + timedelta(hours=48)]),
        "hourly": hourly, "step": step, "temp_line": temp_line(hourly), "col_w": COL_W,
    }
