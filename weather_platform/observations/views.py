from datetime import timedelta

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from core.charts import line_chart
from core.models import Branch, Station

from .amos import amos_view
from .models import Observation, latest_observations
from .svg import wind_dial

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


def amos(request):
    """AMOS 실시간 표출 (기상정보지원기 핵심 기능 승계, FR-08)."""
    bases = list(Station.objects.filter(branch=Branch.AF, is_airbase=True))
    code = request.GET.get("station") or (bases[0].code if bases else None)
    station = next((b for b in bases if b.code == code), bases[0] if bases else None)
    ob = station.observations.filter(source="AMOS").first() if station else None
    dial = wind_dial(ob.wind_dir, ob.wind_speed_kt, station.runway_headings) if ob else ""
    from operations.impact import crosswind
    xw = crosswind(ob.wind_dir, ob.wind_speed_kt, station.runway_headings) if ob else None
    return render(request, "observations/amos.html", {
        "bases": bases, "station": station, "ob": ob, "dial": dial, "crosswind": xw,
    })


def amos_base(request, slug):
    """비행단 한 곳의 AMOS 실황 (관측/실황 메뉴: 계룡·서산·김해·광주·청주)."""
    station = get_object_or_404(Station, code=dict(AMOS_BASES)[slug])
    ob = station.observations.filter(source="AMOS").order_by("-obs_time").first()
    return render(request, "observations/amos_station.html", {
        "station": station, "ob": ob, "amos": amos_view(station, ob) if ob else None,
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
