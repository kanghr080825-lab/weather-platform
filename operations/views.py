from datetime import datetime, timedelta

from django.shortcuts import redirect, render
from django.utils import timezone

from core.models import Station

from . import airbase_overview, impact
from .astro import sun_table
from .models import MissionProfile, Pirep


def impact_view(request):
    """작전영향 평가: 기지·임무·기간을 고르면 시간대별 가/제한/불가 판정표 (FR-04)."""
    stations = Station.objects.filter(is_airbase=True)
    missions = MissionProfile.objects.all()
    station = stations.filter(code=request.GET.get("station")).first() or stations.first()
    mission = missions.filter(pk=request.GET.get("mission") or 0).first() or missions.first()
    hours = max(1, min(int(request.GET.get("hours") or 24), 72))
    now = timezone.now()
    rows = impact.assess_period(station, mission, now, now + timedelta(hours=hours)) if station and mission else []
    overview = []
    if mission and request.GET.get("all"):
        for s in stations:
            r = impact.assess_period(s, mission, now, now + timedelta(hours=hours))
            overview.append((s, impact.summarize(r), r))
    return render(request, "operations/impact.html", {
        "stations": stations, "missions": missions, "station": station, "mission": mission, "hours": hours,
        "hour_options": [6, 12, 24, 48], "rows": rows, "overall": impact.LABEL[impact.summarize(rows)] if rows else None,
        "overall_code": impact.summarize(rows), "overview": overview,
        "thresholds": impact.thresholds_for(mission, station) if mission else [],
    })


def pirep(request):
    return render(request, "operations/pirep.html", {"items": Pirep.objects.select_related("station")[:50]})


def sun(request):
    stations = Station.objects.filter(is_airbase=True)
    station = stations.filter(code=request.GET.get("station")).first() or stations.first()
    today = timezone.localdate()
    try:
        year = int(request.GET.get("year") or today.year)
        month = int(request.GET.get("month") or today.month)
        datetime(year, month, 1)
    except ValueError:
        year, month = today.year, today.month
    rows = sun_table(station.lat, station.lon, year, month) if station else []
    return render(request, "operations/sun.html", {
        "stations": stations, "station": station, "year": year, "month": month, "rows": rows, "today": today,
        "months": range(1, 13),
    })


def opwx(request):
    """작전기상 › 비행작전 › 비행기지 작전기상: 공군 비행기지 12곳 전체 현황.
    iframe 없이 이 서버에서 직접 그린다 (자료: data/airbase_overview.json 스냅샷)."""
    return render(request, "operations/opwx_overview.html", airbase_overview.context())


def opwx_climate(request):
    """예전 주소. 기후 분석은 이제 플랫폼 안에서 바로 실행된다(climate:airbase)."""
    return redirect("climate:airbase")
