from datetime import timedelta

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from core.charts import line_chart
from core.models import Branch, Station

from .models import Observation, latest_observations
from .svg import wind_dial

TITLES = {Branch.AF: "공군관측", Branch.CIVIL: "민간공항", Branch.KMA: "기상청관측"}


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
    from config.weather_db import observation_latest
    import json
    response = observation_latest(request)
    payload = json.loads(response.content) if response.status_code in (200,503) else {}
    return render(request, "observations/canonical.html", {"rows": payload.get("results", []), "unavailable": response.status_code != 200}, status=200 if response.status_code == 200 else 503)


def station_detail(request, code):
    station = get_object_or_404(Station, code=code)
    last = station.observations.order_by("-obs_time").values_list("obs_time", flat=True).first()
    since = (last or timezone.now()) - timedelta(hours=24)  # 최신 관측 기준 24시간 (과거 시점 데이터도 표시)
    obs = list(station.observations.filter(obs_time__gte=since).order_by("obs_time"))
    charts = [
        line_chart([(o.obs_time, o.temperature_c) for o in obs], title="기온", unit="℃", color="#d0533f"),
        line_chart([(o.obs_time, o.wind_speed_kt) for o in obs], title="풍속", unit="kt"),
        line_chart([(o.obs_time, o.visibility_m) for o in obs], title="시정", unit="m", color="#5b8c3a"),
    ]
    return render(request, "observations/station.html", {
        "station": station, "obs": list(reversed(obs)), "charts": [c for c in charts if c],
    })


def base_detail(request, code):
    """지점 관측·예보 상세 (관측 상황판 > 관측·예보)."""
    from . import detail

    station = get_object_or_404(Station, code=code)
    data = detail.build(request.user, station, request.GET.get("mission"), request.GET.get("step", 3))
    data["bases"] = Station.objects.filter(is_airbase=True)
    data["nk_bases"] = Station.objects.filter(branch=Branch.GTS).order_by("-lat")
    data["is_gts"] = station.branch == Branch.GTS
    return render(request, "observations/base_detail.html", data)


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
