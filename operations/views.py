from datetime import datetime, timedelta

from django.conf import settings
from django.shortcuts import render
from django.utils import timezone

from core.models import Station

from . import impact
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


def _opwx_page(request, path, title, subtitle):
    """rokaf-opwx 대시보드의 한 화면을 플랫폼 안(iframe)에 띄운다.
    주소는 PLATFORM['OPWX_URL'], 비어 있으면 '이 서버와 같은 호스트:OPWX_PORT'."""
    base = settings.PLATFORM.get("OPWX_URL") or (
        f"{request.scheme}://{request.get_host().rsplit(':', 1)[0]}:{settings.PLATFORM.get('OPWX_PORT', 8010)}/")
    return render(request, "operations/opwx.html",
                  {"opwx_url": base.rstrip("/") + "/" + path, "title": title, "subtitle": subtitle})


def opwx(request):
    """작전기상 › 비행작전 › 비행기지 작전기상: rokaf-opwx '전체 현황'.
    embed=1: rokaf-opwx 의 왼쪽 메뉴·사이드바 없이 전체 현황 본문만 띄운다."""
    return _opwx_page(request, "?embed=1", "비행기지 작전기상",
                      "공군 비행기지 12곳의 실황 색상 등급·비행 가능 여부·단기 예측 (rokaf-opwx 전체 현황 연동)")


def opwx_climate(request):
    """일반기상 › 기상통계 › 기후 분석: rokaf-opwx '기후 분석'(로컬 30년, Render 배포판 10년).
    embed=1: rokaf-opwx 의 왼쪽 메뉴·사이드바 없이 기후 분석 본문만 띄운다."""
    return _opwx_page(request, "climate/?embed=1", "기후 분석",
                      "공군 비행기지 12곳의 작전기상 기후 — 비행 가능률·위험기상 일수·추세·바람장미 (rokaf-opwx 연동)")
