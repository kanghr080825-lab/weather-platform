"""GIS-AI 통합 지도 (설계서 7장). 지도는 플랫폼의 기본 화면이며 대화와 양방향 연동한다."""
from datetime import timedelta

from django.conf import settings
from django.http import Http404, JsonResponse
from django.templatetags.static import static
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from forecasts.models import WeatherWarning, forecast_series
from imagery.models import ImageKind
from imagery.services import latest_frames
from observations.models import latest_observations
from operations import impact
from operations.models import MissionProfile

from . import dashboard, demo_pages, demo_severe
from .models import Branch, Station
from .utils import audit, get_profile


def home(request):
    profile = get_profile(request.user)
    radar = latest_frames(ImageKind.RADAR, count=1, clearance=profile.clearance)
    from django.urls import reverse

    from imagery import sat_ir

    stored = sat_ir.stored()   # 인터넷 위성이 안 될 때 겹칠 저장 영상(흑백 적외, 지난 영상)
    sat = {"url": reverse("imagery:sat_frame", args=[stored[-1]]), "bbox": list(sat_ir.BBOX),
           "time": sat_ir.label(stored[-1])} if stored else None
    return render(request, "core/home.html", {
        "missions": MissionProfile.objects.all(),
        "warnings": WeatherWarning.objects.filter(active=True),
        "map_bbox": list(settings.PLATFORM["MAP_BBOX"]),
        "tile_url": settings.PLATFORM["MAP_TILE_URL"],
        "radar": radar[-1] if radar else None,
        "satellite": sat,
        "init": {k: request.GET.get(k, "") for k in ("station", "hour", "mission", "overlay", "map")},
        "dash": dashboard.build(request.GET.get("base"), profile, request.GET.get("region", "south")),
        "provinces_url": static("data/kostat_provinces_2013.json"),
        "north_url": static("data/ne_korea_north.json"),  # 북한 도 경계·주변국 땅·휴전선 (Natural Earth)
        "disaster": demo_pages.disaster_brief(),  # 재난·안전 '주의' 이상이면 상단 경보 띠 (예시 자료)
    })


# 상황판 지도 지점: 공군 비행장 + 북한 GTS 관측지점 (민간공항·기상청 지점은 지도에서 뺀다)
MAP_BRANCHES = (Branch.AF, Branch.GTS)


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
    stations = list(Station.objects.filter(branch__in=MAP_BRANCHES))
    latest = latest_observations(stations)
    wx, wx_source = _map_weather(stations, when)
    demo_on = demo_severe.enabled()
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
            "airbase": s.is_airbase, "gts": s.branch == Branch.GTS, "values": values, "source": src, "grade": grade,
            "grade_label": impact.LABEL[grade], "reasons": reasons,
            "wx": wx.get(s.code),  # 지도 날씨·기온·일강수 (wx_source 참고)
            "rain_demo": demo_severe.daily_rain(s.lon, s.lat) if demo_on else None,  # 시연 집중호우 일강수
        })
    warns = [{"area": w.area, "kind": w.kind, "level": w.get_level_display(),
              "stations": [s.code for s in w.stations.all()]} for w in WeatherWarning.objects.filter(active=True)]
    return JsonResponse({"time": timezone.localtime(when).strftime("%m/%d %H:%M"), "mission": str(mission or ""),
                         "date": timezone.localtime(when).strftime("%m/%d"), "wx_source": wx_source,
                         "demo_severe": demo_severe.LABEL if demo_on else "",
                         "stations": out, "warnings": warns})


def _map_weather(stations, when):
    """지도 날씨 모드 값: 인터넷(Open-Meteo 모델)을 먼저 쓰고, 꺼졌거나 실패하면 가상값. (값, 출처 글)"""
    from . import live_weather

    if live_weather.enabled():
        try:
            got = live_weather.map_weather([(s.code, s.lat, s.lon) for s in stations], when)
            if got:
                return got, "Open-Meteo 모델값(관측 아님)"
        except Exception:  # noqa: BLE001 — 인터넷 오류는 가상값으로 대신한다
            pass
    return {s.code: dashboard.virtual_weather(s, when) for s in stations}, "가상 데이터(시연)"


def api_live(request):
    """지도에서 고른 지점의 인터넷 관측(METAR) + 3일 예보(Open-Meteo). ?code=지점코드"""
    from . import live_weather

    station = Station.objects.filter(code=request.GET.get("code", ""), branch__in=MAP_BRANCHES).first()
    if station is None:
        return JsonResponse({"error": "지점 없음"}, status=404)
    af_icaos = [i for i in Station.objects.filter(branch=Branch.AF).values_list("icao", flat=True) if i]
    return JsonResponse(live_weather.station_live(station, af_icaos))


def api_overlays(request):
    """지도에 겹칠 인터넷 레이더(RainViewer)·위성(NASA GIBS Himawari) 영상 정보."""
    from . import live_weather

    # 지도는 칸 모양에 맞춰 한반도보다 넓게 보이므로 영상도 한반도 범위보다 넉넉하게 받는다
    w, s, e, n = settings.PLATFORM["MAP_BBOX"]
    data = live_weather.overlays([w - 3.5, s - 1.4, e + 3.3, n + 1.4])
    if demo_severe.enabled():   # 시연: 레이더를 가상 집중호우 영상으로 바꾼다 (위성은 그대로 인터넷 영상)
        data["radar"] = {"tiles": [{"url": reverse("core:demo_radar"), "bbox": list(DEMO_RADAR_BBOX)}],
                         "time": timezone.localtime().strftime("%H:%M"), "source": demo_severe.LABEL, "demo": True}
    return JsonResponse(data)


DEMO_RADAR_BBOX = (123.0, 32.5, 132.0, 43.5)


def demo_radar(request):
    """시연용 가상 집중호우 레이더 영상(PNG). 같은 그림이라 하루 캐시한다."""
    from django.core.cache import cache
    from django.http import HttpResponse

    png = cache.get("demo:radar:v3")
    if png is None:
        png = demo_severe.radar_png(DEMO_RADAR_BBOX)
        cache.set("demo:radar:v3", png, 86400)
    resp = HttpResponse(png, content_type="image/png")
    resp["Cache-Control"] = "public, max-age=3600"
    return resp


FEEDBACK_KINDS = {"sat_report", "radar_report", "graphcast_report", "answer", "knowledge_answer"}


def api_feedback(request):
    """AI 해석 평가(👍/👎). GET ?kind&ref → 내 평가·집계, POST {kind, ref, rating(1/-1/0), summary} → 저장(0이면 취소)."""
    import json

    from django.db.models import Count, Q

    from .models import AIFeedback

    if request.method == "POST":
        try:
            body = json.loads(request.body or "{}")
        except ValueError:
            return JsonResponse({"error": "invalid json"}, status=400)
        kind, ref = str(body.get("kind", "")), str(body.get("ref", ""))[:200]
        rating = body.get("rating")
    else:
        kind, ref, rating = request.GET.get("kind", ""), request.GET.get("ref", "")[:200], None
    if kind not in FEEDBACK_KINDS or not ref:
        return JsonResponse({"error": "kind·ref 가 필요합니다"}, status=400)
    if request.method == "POST":
        if rating in (1, -1):
            AIFeedback.objects.update_or_create(
                user=request.user, kind=kind, ref=ref,
                defaults={"rating": rating, "summary": str(body.get("summary", ""))[:4000],
                          "comment": str(body.get("comment", ""))[:500]})
        elif rating == 0:
            AIFeedback.objects.filter(user=request.user, kind=kind, ref=ref).delete()
        else:
            return JsonResponse({"error": "rating 은 1, -1, 0"}, status=400)
        audit(request, "ai_feedback", f"{kind}:{ref}", rating=rating)
    qs = AIFeedback.objects.filter(kind=kind, ref=ref)
    agg = qs.aggregate(up=Count("pk", filter=Q(rating=1)), down=Count("pk", filter=Q(rating=-1)))
    mine = qs.filter(user=request.user).values_list("rating", flat=True).first()
    return JsonResponse({"kind": kind, "ref": ref, "mine": mine or 0, **agg})


def api_aoi(request):
    """관심지역(AOI) 요약: bbox=W,S,E,N 안의 지점 실황·작전영향 (설계서 7.2)."""
    try:
        w, s, e, n = (float(x) for x in request.GET["bbox"].split(","))
    except (KeyError, ValueError):
        return JsonResponse({"error": "bbox=W,S,E,N 형식"}, status=400)
    mission = _mission(request)
    stations = list(Station.objects.filter(branch__in=MAP_BRANCHES).filter(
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
    # 항공기상관측 · 재난/안전 실황: 데이터원 연계 전까지 예시(합성) 자료로 화면을 채운다 (core/demo_pages.py)
    if slug in ("air-obs", "disaster-safety"):
        from . import demo_pages
        ctx = demo_pages.context(slug)
        ctx.update({"title": title, "group": group})
        return render(request, "core/demo_%s.html" % slug.replace("-", "_"), ctx)
    return render(request, "core/planned.html", {"title": title, "group": group, "desc": desc, "related": related})
