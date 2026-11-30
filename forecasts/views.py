from datetime import timedelta

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin

from core.charts import line_chart
from core.inline_doc import inline_page
from core.models import Station

from .models import ForecastKind, WeatherWarning, forecast_series, visible_forecasts


def _list(request, kind, template="forecasts/list.html"):
    items = visible_forecasts(request.user).filter(kind=kind).select_related("station")[:30]
    return render(request, template, {"title": ForecastKind(kind).label, "items": items})


def national(request):
    return _list(request, ForecastKind.NATIONAL)


def weekly(request):
    return _list(request, ForecastKind.WEEKLY)


def taf(request):
    latest = {}
    for f in visible_forecasts(request.user).filter(kind=ForecastKind.TAF).select_related("station"):
        latest.setdefault(f.station_id, f)
    return render(request, "forecasts/list.html", {"title": ForecastKind.TAF.label, "items": list(latest.values())})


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


def lightning(request):
    """낙뢰예측 시험 화면 (기상모델 메뉴). 시안(static/lightning/index.html)을 iframe 없이 이 페이지 안에 넣는다."""
    doc = inline_page(settings.BASE_DIR / "static" / "lightning" / "index.html", static("lightning/"))
    return render(request, "forecasts/lightning.html", {"lx_css": doc.css, "lx_html": doc.html})


@xframe_options_sameorigin
def lightning_frame(request):
    """낙뢰예측 시험 시안 원본(정적 HTML). 외부 네트워크 요청과 API 키를 쓰지 않는다."""
    html = (settings.BASE_DIR / "static" / "lightning" / "index.html").read_text(encoding="utf-8")
    # 시안이 상대 경로로 부르는 파일을 /static/lightning/ 주소로 바꾼다 (<base> 를 쓰면 href="#main" 이 깨진다)
    prefix = static("lightning/")
    for name in ("style.css", "app.js", "forecast-data.js"):
        html = html.replace(f'"{name}"', f'"{prefix}{name}"')
    return HttpResponse(html, content_type="text/html; charset=utf-8")
