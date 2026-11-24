"""GIS-AI 통합 지도 (설계서 7장). 지도는 플랫폼의 기본 화면이며 대화와 양방향 연동한다."""
from datetime import timedelta

from django.conf import settings
from django.http import Http404, JsonResponse
from django.templatetags.static import static
from django.shortcuts import redirect, render
from django.utils import timezone

from forecasts.models import WeatherWarning, forecast_series
from imagery.models import ImageKind
from imagery.services import latest_frames
from observations.models import latest_observations
from operations import impact
from operations.models import MissionProfile

from . import dashboard
from .models import Branch, Station
from .utils import audit, get_profile


def home(request):
    profile = get_profile(request.user)
    radar = latest_frames(ImageKind.RADAR, count=1, clearance=profile.clearance)
    sat = latest_frames(ImageKind.SATELLITE, count=1, clearance=profile.clearance)
    return render(request, "core/home.html", {
        "missions": MissionProfile.objects.all(),
        "warnings": WeatherWarning.objects.filter(active=True),
        "map_bbox": list(settings.PLATFORM["MAP_BBOX"]),
        "tile_url": settings.PLATFORM["MAP_TILE_URL"],
        "radar": radar[-1] if radar else None,
        "satellite": sat[-1] if sat else None,
        "init": {k: request.GET.get(k, "") for k in ("station", "hour", "mission", "overlay")},
        "dash": dashboard.build(request.GET.get("base"), profile, request.GET.get("region", "south")),
        "provinces_url": static("data/kostat_provinces_2013.json"),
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
    stations = list(Station.objects.exclude(branch=Branch.GTS))  # 상황판 지도는 남한 지점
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
            "vtemp": dashboard.virtual_temp(s, when),  # 지도 라벨용 가상 기온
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
    stations = list(Station.objects.exclude(branch=Branch.GTS).filter(
        lon__gte=min(w, e), lon__lte=max(w, e), lat__gte=min(s, n), lat__lte=max(s, n)))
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


def placeholder(request, name):
    return render(request, "core/placeholder.html", {"name": name})


def set_mode(request, mode):
    """일반기상/작전기상 전환. 세션에 저장하고 해당 모드의 첫 메뉴로 이동한다."""
    from .context_processors import MODES

    if mode not in MODES:
        raise Http404
    request.session["ui_mode"] = mode
    _, _, items = MODES[mode]["menu"][0]
    _, name, args = items[0]
    return redirect(name, *args)


def planned(request, slug):
    """신규 메뉴(화면 준비 중) 안내."""
    # BEGIN: jeraldinekr-max implement existing lightning menu without adding a menu
    if slug == "lightning":
        from .lightning_views import page
        return page(request)
    # END: jeraldinekr-max implement existing lightning menu without adding a menu
    from .context_processors import PLANNED

    if slug not in PLANNED:
        raise Http404
    title, group, desc, related = PLANNED[slug]
    return render(request, "core/planned.html", {"title": title, "group": group, "desc": desc, "related": related})
