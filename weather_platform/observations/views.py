from datetime import timedelta

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from core.charts import line_chart
from core.models import Branch, Station

from .amos import amos_view
from .models import Observation, latest_observations

TITLES = {Branch.AF: "공군관측", Branch.CIVIL: "민간공항", Branch.KMA: "기상청관측"}

# 관측/실황 메뉴의 비행단 AMOS 페이지: (URL 조각, 지점 코드). 메뉴 순서는 core/context_processors.py 가 정한다.
AMOS_BASES = (("gyeryong", "K-GR"), ("seosan", "K-76"), ("gimhae", "K-1"), ("gwangju", "K-57"),
              ("cheongju", "K-59"))


def _current(request, branch):
    stations = Station.objects.filter(branch=branch)
    latest = latest_observations(stations)
    rows = [(s, latest.get(s.id)) for s in stations]
    return render(request, "observations/current.html", {
        "title": TITLES[branch], "rows": rows, "now": timezone.now(),
    })


def current_af(request):
    return _current(request, Branch.AF)


def current_civil(request):
    return _current(request, Branch.CIVIL)


def current_kma(request):
    return _current(request, Branch.KMA)


def station_detail(request, code):
    station = get_object_or_404(Station, code=code)
    since = timezone.now() - timedelta(hours=24)
    obs = list(station.observations.filter(obs_time__gte=since).order_by("obs_time"))
    charts = [
        line_chart([(o.obs_time, o.temperature_c) for o in obs], title="기온", unit="℃", color="#d0533f"),
        line_chart([(o.obs_time, o.wind_speed_kt) for o in obs], title="풍속", unit="kt"),
        line_chart([(o.obs_time, o.visibility_m) for o in obs], title="시정", unit="m", color="#5b8c3a"),
    ]
    return render(request, "observations/station.html", {
        "station": station, "obs": list(reversed(obs)), "charts": [c for c in charts if c],
    })


def amos_page(request):
    """AMOS 실황 (관측/실황 > AMOS). 상단 드롭다운에서 기지를 고르며, ?station= 에 기지 조각을 넣는다."""
    codes = dict(AMOS_BASES)
    slug = request.GET.get("station")
    if slug not in codes:
        slug = AMOS_BASES[0][0]
    stations = {s.code: s for s in Station.objects.filter(code__in=codes.values())}
    station = get_object_or_404(Station, code=codes[slug])
    bases = [{"slug": s, "name": stations[c].name, "selected": s == slug}
             for s, c in AMOS_BASES if c in stations]
    ob = station.observations.filter(source="AMOS").order_by("-obs_time").first()
    return render(request, "observations/amos_station.html", {
        "station": station, "ob": ob, "amos": amos_view(station, ob) if ob else None, "bases": bases,
    })


def api_latest(request):
    """GET /obs/api/latest?station=RKTU  — 에이전트·외부 연계용 정확한 수치 조회 도구."""
    stations = Station.objects.all()
    if request.GET.get("station"):
        stations = stations.filter(code=request.GET["station"])
    data = []
    for sid, ob in latest_observations(stations).items():
        data.append({
            "station": ob.station.code, "name": ob.station.name, "obs_time": ob.obs_time.isoformat(),
            "source": ob.source, "qc_flag": ob.qc_flag, **ob.as_values(),
        })
    return JsonResponse({"results": data})
