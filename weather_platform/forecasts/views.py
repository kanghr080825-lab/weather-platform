from datetime import timedelta

from django.shortcuts import render
from django.utils import timezone

from core.charts import line_chart
from core.models import Station

from .models import Forecast, ForecastKind, WeatherWarning, forecast_series


def _list(request, kind, template="forecasts/list.html"):
    items = Forecast.objects.filter(kind=kind).select_related("station")[:30]
    return render(request, template, {"title": ForecastKind(kind).label, "items": items})


def national(request):
    return _list(request, ForecastKind.NATIONAL)


def weekly(request):
    return _list(request, ForecastKind.WEEKLY)


def taf(request):
    """기지 예보: 기지를 고르면 개황·일출월출·강수예보·중기 일별예보를 보여 주고 TAF 원문을 덧붙인다."""
    from core.utils import get_profile
    from . import base_forecast
    stations = list(Station.objects.filter(is_airbase=True).order_by("name"))
    station = next((s for s in stations if s.code == request.GET.get("station")), None)
    if station is None:
        home_id = getattr(get_profile(request.user), "home_station_id", None)
        station = next((s for s in stations if s.id == home_id), None) or (stations[0] if stations else None)
    data = base_forecast.summarize(station) if station else {"has_data": False}
    taf_text = Forecast.objects.filter(kind=ForecastKind.TAF, station=station).first() if station else None
    return render(request, "forecasts/base_forecast.html", {
        "station": station, "d": data, "taf": taf_text,
        "map_stations": [{"code": s.code, "name": s.name.replace("공항", ""), "lat": s.lat, "lon": s.lon} for s in stations],
        "map_selected": station.code if station else "",
    })


def taf_panel(request, code):
    """홈 화면용 기지예보 패널(HTML 조각). 기지가 아닌 관측소는 안내만 보여 준다."""
    from django.http import Http404

    from . import base_forecast
    station = Station.objects.filter(code=code).first()
    if station is None:
        raise Http404
    data = base_forecast.summarize(station) if station.is_airbase else {"has_data": False}
    return render(request, "forecasts/_bf_panel.html", {"station": station, "d": data, "airbase": station.is_airbase})


def mapfc(request):
    """지도기반예보: 지점 표시를 바탕으로 위성·레이더 영상을 겹쳐 보는 전체화면 지도.

    처음 화면은 레이더 자료가 나오는 범위 전체에 맞춘다(영상이 없으면 설정의 기본 지도 범위).
    """
    from django.conf import settings

    from core.utils import get_profile
    from imagery.models import ImageKind
    from imagery.services import latest_frames

    clearance = get_profile(request.user).clearance

    def frames(kind):
        items = latest_frames(kind, count=12, clearance=clearance)
        if not items:
            return {"bbox": None, "frames": []}
        last = items[-1]
        return {"bbox": [last.west, last.south, last.east, last.north], "product": last.product, "source": last.source,
                "frames": [{"url": p.image.url, "t": p.valid_time.isoformat(),
                            "kst": timezone.localtime(p.valid_time).strftime("%m/%d %H:%M")} for p in items]}

    radar, satellite = frames(ImageKind.RADAR), frames(ImageKind.SATELLITE)
    extent = radar["bbox"] or list(settings.PLATFORM["MAP_BBOX"])
    stations = [{"code": s.code, "name": s.name.replace("공항", ""), "icao": s.icao or s.code, "lat": s.lat,
                 "lon": s.lon, "airbase": s.is_airbase, "branch": s.get_branch_display()}
                for s in Station.objects.all()]
    return render(request, "forecasts/map_forecast.html", {
        "cfg": {"extent": extent, "radar": radar, "satellite": satellite, "stations": stations},
        "has_radar": bool(radar["frames"]), "has_satellite": bool(satellite["frames"]),
    })


def warnings(request):
    return render(request, "forecasts/warnings.html", {
        "active": WeatherWarning.objects.filter(active=True).prefetch_related("stations"),
        "past": WeatherWarning.objects.filter(active=False)[:20],
    })


def nwp(request):
    """수치예보 지점 시계열 (현행 '수치예보' 메뉴의 메테오그램 표 승계)."""
    stations = Station.objects.filter(is_airbase=True)
    code = request.GET.get("station") or (stations[0].code if stations else "")
    station = stations.filter(code=code).first()
    now = timezone.now()
    points = forecast_series(station, now - timedelta(hours=1), now + timedelta(hours=48)) if station else []
    charts = [c for c in [
        line_chart([(p.valid_time, p.temperature_c) for p in points], title="기온", unit="℃", color="#d0533f"),
        line_chart([(p.valid_time, p.wind_speed_kt) for p in points], title="풍속", unit="kt"),
        line_chart([(p.valid_time, p.visibility_m) for p in points], title="시정", unit="m", color="#5b8c3a"),
        line_chart([(p.valid_time, p.precip_mm) for p in points], title="강수량", unit="mm/h", color="#3a6fd8"),
    ] if c]
    return render(request, "forecasts/nwp.html", {
        "stations": stations, "station": station, "points": points, "charts": charts,
        "issue_time": points[0].issue_time if points else None, "model": points[0].model if points else "",
    })
