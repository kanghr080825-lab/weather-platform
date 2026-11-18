"""GIS-AI 통합 지도 (설계서 7장). 지도는 플랫폼의 기본 화면이며 대화와 양방향 연동한다."""
from datetime import datetime, time, timedelta

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from forecasts.models import WeatherWarning, forecast_series
from imagery.models import ImageKind
from imagery.services import latest_frames
from observations.models import latest_observations
from operations import impact
from operations.astro import sun_table
from operations.models import MissionProfile

from .models import Station
from .utils import audit, get_profile


def home(request):
    profile = get_profile(request.user)
    radar = latest_frames(ImageKind.RADAR, count=1, clearance=profile.clearance)
    sat = latest_frames(ImageKind.SATELLITE, count=1, clearance=profile.clearance)
    return render(request, "core/home.html", {
        "missions": MissionProfile.objects.all(),
        "stations": Station.objects.all(),
        "warnings": WeatherWarning.objects.filter(active=True),
        "map_bbox": list(settings.PLATFORM["MAP_BBOX"]),
        "tile_url": settings.PLATFORM["MAP_TILE_URL"],
        "radar": radar[-1] if radar else None,
        "satellite": sat[-1] if sat else None,
        "init": {k: request.GET.get(k, "") for k in ("station", "hour", "mission", "overlay")},
    })


def _values_at(station, when, latest_obs):
    """시각 when 의 값: 1시간 이내면 관측, 이후면 수치예보."""
    now = timezone.now()
    if when <= now + timedelta(minutes=30):
        ob = latest_obs.get(station.id)
        return (ob.as_values(), f"관측 {timezone.localtime(ob.obs_time):%H:%M}") if ob else (None, "")
    pts = forecast_series(station, when - timedelta(minutes=30), when + timedelta(minutes=30))
    return (pts[0].as_values(), f"예보 {timezone.localtime(pts[0].valid_time):%d일 %H시}") if pts else (None, "")


def _mission(request):
    pk = request.GET.get("mission") or ""
    qs = MissionProfile.objects.all()
    return (qs.filter(pk=pk).first() if pk.isdigit() else None) or qs.filter(name="훈련비행").first() or qs.first()


def api_map(request):
    """지도 상태: 지점별 값과 작전영향 등급. ?hour=0~48&mission=id"""
    hour = max(0, min(int(request.GET.get("hour") or 0), 48))
    mission = _mission(request)
    when = timezone.now() + timedelta(hours=hour)
    stations = list(Station.objects.all())
    latest = latest_observations(stations)
    out = []
    for s in stations:
        values, src = _values_at(s, when, latest)
        grade = impact.UNKNOWN
        reasons = []
        if values and mission and s.is_airbase:
            res = impact.evaluate(values, impact.thresholds_for(mission, s), s.runway_headings)
            grade, reasons = res.grade, res.reasons
        out.append({
            "code": s.code, "name": s.name, "icao": s.icao, "lat": s.lat, "lon": s.lon, "branch": s.branch,
            "airbase": s.is_airbase, "values": values, "source": src, "grade": grade,
            "grade_label": impact.LABEL[grade], "reasons": reasons,
        })
    warns = [{"area": w.area, "kind": w.kind, "level": w.get_level_display(),
              "stations": [s.code for s in w.stations.all()]} for w in WeatherWarning.objects.filter(active=True)]
    return JsonResponse({"time": timezone.localtime(when).strftime("%m/%d %H:%M"), "mission": str(mission or ""),
                         "stations": out, "warnings": warns})


def api_aoi(request):
    """관심지역(AOI) 요약: bbox=W,S,E,N 안의 지점 실황·작전영향 (설계서 7.2)."""
    try:
        w, s, e, n = (float(x) for x in request.GET["bbox"].split(","))
    except (KeyError, ValueError):
        return JsonResponse({"error": "bbox=W,S,E,N 형식"}, status=400)
    mission = _mission(request)
    stations = list(Station.objects.filter(lon__gte=min(w, e), lon__lte=max(w, e), lat__gte=min(s, n), lat__lte=max(s, n)))
    latest = latest_observations(stations)
    now = timezone.now()
    rows = []
    for st in stations:
        ob = latest.get(st.id)
        worst = impact.UNKNOWN
        if mission and st.is_airbase:
            worst = impact.summarize(impact.assess_period(st, mission, now, now + timedelta(hours=6)))
        rows.append({"name": st.name, "code": st.code,
                     "vis": ob.visibility_m if ob else None, "cig": ob.ceiling_ft if ob else None,
                     "wind": f"{ob.wind_dir or 0:03d}/{ob.wind_speed_kt:g}" if ob and ob.wind_speed_kt is not None else "-",
                     "temp": ob.temperature_c if ob else None, "wx": ob.weather if ob else "",
                     "impact6h": impact.LABEL[worst], "grade": worst})
    audit(request, "aoi_query", f"{w:.2f},{s:.2f},{e:.2f},{n:.2f}", stations=len(rows))
    return JsonResponse({"mission": str(mission or ""), "stations": rows})


WEEKDAYS = "월화수목금토일"
DAILY_DAYS = 5  # 홈 화면 '일별 예보'에 보여 줄 날짜 수(오늘 포함)
SKY_RANK = {"clear": 0, "partly": 1, "cloudy": 2, "overcast": 3, "fog": 4, "rain": 5, "snow": 6, "thunder": 7}
SKY_LABEL = {"clear": "맑음", "partly": "구름조금", "cloudy": "구름많음", "overcast": "흐림", "fog": "안개",
             "rain": "비", "snow": "눈", "thunder": "뇌우"}


def sky_key(weather="", clouds=""):
    """현천(-RA, TS…)·운량(4SC050) 또는 예보 하늘상태(SKC/BKN/-RA)를 아이콘 키로 바꾼다."""
    text = f"{weather or ''} {clouds or ''}".upper()
    if "TS" in text:
        return "thunder"
    if "SN" in text:
        return "snow"
    if "RA" in text or "DZ" in text or "SH" in text:
        return "rain"
    if "FG" in text or "BR" in text:
        return "fog"
    if "OVC" in text:
        return "overcast"
    if "BKN" in text:
        return "cloudy"
    if "SCT" in text or "FEW" in text:
        return "partly"
    oktas = [int(p[0]) for p in (clouds or "").split() if p[:1].isdigit()]
    if oktas:
        top = max(oktas)
        return "overcast" if top >= 7 else "cloudy" if top >= 5 else "partly" if top >= 2 else "clear"
    return "clear"


def _kt_to_ms(kt):
    return None if kt is None else round(kt * 0.514444, 1)


def _day_label(d):
    return f"{d.day}일({WEEKDAYS[d.weekday()]})"


def api_station(request, code):
    """지점 상세(현재날씨 패널·시간별·일별 예보): ?mission=id"""
    station = Station.objects.filter(code=code).first()
    if station is None:
        return JsonResponse({"error": "지점 없음"}, status=404)
    mission = _mission(request)
    now = timezone.now()
    local_now = timezone.localtime(now)

    sun_rows = sun_table(station.lat, station.lon, local_now.year, local_now.month)
    sun_today = sun_rows[local_now.day - 1]
    rise, sset = sun_today["sunrise"], sun_today["sunset"]

    def is_night(t):
        if not (rise and sset):
            return False
        lt = timezone.localtime(t)
        return not (rise.time() <= lt.time() < sset.time())

    ob = latest_observations([station]).get(station.id)
    current = None
    if ob:
        key = sky_key(ob.weather, ob.clouds)
        current = {
            "time": f"{timezone.localtime(ob.obs_time):%m.%d.}({WEEKDAYS[timezone.localtime(ob.obs_time).weekday()]}) "
                    f"{timezone.localtime(ob.obs_time):%H:%M}",
            "source": ob.get_source_display(), "temp": ob.temperature_c, "dewpoint": ob.dewpoint_c,
            "humidity": ob.humidity, "wind_dir": ob.wind_dir, "wind_kt": ob.wind_speed_kt,
            "wind_ms": _kt_to_ms(ob.wind_speed_kt), "gust_kt": ob.gust_kt, "vis": ob.visibility_m,
            "cig": ob.ceiling_ft, "precip": ob.precip_mm, "qnh": ob.qnh_inhg, "weather": ob.weather,
            "clouds": ob.clouds, "qc": ob.qc_flag, "sky": key, "sky_label": SKY_LABEL[key],
            "night": is_night(ob.obs_time), "age_min": int((now - ob.obs_time).total_seconds() // 60),
        }

    thresholds = impact.thresholds_for(mission, station) if mission and station.is_airbase else []
    grade = None
    if current and thresholds:
        res = impact.evaluate(ob.as_values(), thresholds, station.runway_headings)
        grade = {"grade": res.grade, "label": res.grade_label, "reasons": res.reasons}

    hourly, daily = [], {}
    prev_date = None
    # 일별 예보는 오늘부터 5일(오늘 포함), 시간별 예보는 앞으로 48시간만 보여 준다.
    daily_end = timezone.make_aware(datetime.combine(local_now.date() + timedelta(days=DAILY_DAYS), time.min)) \
        - timedelta(seconds=1)  # forecast_series 의 끝은 '이하'이므로 다음 날 00시 자료는 뺀다
    hourly_end = now + timedelta(hours=48)
    for p in forecast_series(station, now, daily_end):
        lt = timezone.localtime(p.valid_time)
        key = sky_key(p.sky)
        g = impact.evaluate(p.as_values(), thresholds, station.runway_headings).grade if thresholds else None
        if p.valid_time <= hourly_end:
            hourly.append({
                "date": _day_label(lt), "new_day": lt.date() != prev_date, "hour": f"{lt:%H}시",
                "sky": key, "sky_label": SKY_LABEL[key], "night": is_night(p.valid_time), "temp": p.temperature_c,
                "pop": p.pop, "precip": p.precip_mm, "wind_dir": p.wind_dir, "wind_kt": p.wind_speed_kt,
                "wind_ms": _kt_to_ms(p.wind_speed_kt), "vis": p.visibility_m, "cig": p.ceiling_ft,
                "grade": g, "grade_label": impact.LABEL[g] if g else "",
            })
            prev_date = lt.date()
        d = daily.setdefault(lt.date(), {"label": _day_label(lt), "temps": [], "pop": 0, "am": "clear", "pm": "clear",
                                         "grade": None})
        if p.temperature_c is not None:
            d["temps"].append(p.temperature_c)
        d["pop"] = max(d["pop"], p.pop or 0)
        half = "am" if lt.hour < 12 else "pm"
        if SKY_RANK[key] > SKY_RANK[d[half]]:
            d[half] = key
        if g and (d["grade"] is None or impact.RANK[g] > impact.RANK[d["grade"]]):
            d["grade"] = g

    today = local_now.date()
    days = []
    for day, d in sorted(daily.items()):
        offset = (day - today).days
        days.append({
            "label": d["label"], "rel": {0: "오늘", 1: "내일", 2: "모레"}.get(offset, ""),
            "min": min(d["temps"]) if d["temps"] else None, "max": max(d["temps"]) if d["temps"] else None,
            "pop": d["pop"], "am": d["am"], "pm": d["pm"], "am_label": SKY_LABEL[d["am"]],
            "pm_label": SKY_LABEL[d["pm"]], "grade": d["grade"],
            "grade_label": impact.LABEL[d["grade"]] if d["grade"] else "",
        })

    warns = [{"kind": w.kind, "level": w.get_level_display(), "area": w.area}
             for w in WeatherWarning.objects.filter(active=True, stations=station)]
    return JsonResponse({
        "station": {"code": station.code, "name": station.name, "icao": station.icao, "airbase": station.is_airbase,
                    "branch": station.get_branch_display(), "elevation": station.elevation_m,
                    "runways": station.runways},
        "mission": str(mission or ""), "current": current, "grade": grade, "warnings": warns,
        "sun": {"rise": f"{rise:%H:%M}" if rise else "-", "set": f"{sset:%H:%M}" if sset else "-"},
        "updated": f"{local_now:%m.%d.}({WEEKDAYS[local_now.weekday()]}) {local_now:%H:%M}",
        "hourly": hourly, "daily": days,
    })


def space_forecast(request):
    """우주기상 › 우주기상예보: R·S·G 등급과 작전 영향 4일 예보 종합."""
    from . import spaceweather
    return render(request, "core/space_forecast.html", spaceweather.summary())


def placeholder(request, name):
    from .context_processors import PLANNED
    group, note = PLANNED.get(name, ("", ""))
    return render(request, "core/placeholder.html", {"name": name, "group": group, "note": note})
