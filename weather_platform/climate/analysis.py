"""기상분석 › 데이터분석: DB 의 항공기상관측 자료를 요소별로 추출해 일별·월별·임의 기간으로 지점별 통계를 낸다.

기간은 한국표준시(KST) 날짜 기준이며, 저장된 UTC 시각으로 환산해 조회한다. QC 불량(fail) 자료는 제외한다.
"""
import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone as dt_tz

from django.db.models import Avg, Count, Max, Min, Sum
from django.db.models.functions import TruncDate

from core.models import Station
from observations.models import Observation

KST = dt_tz(timedelta(hours=9))
MAX_DAYS = 366


@dataclass(frozen=True)
class Element:
    key: str
    label: str
    field: str
    unit: str
    scale: float = 1.0
    decimals: int = 1
    palette: str = "temp"
    default_stat: str = "mean"
    stats: tuple = ("mean", "max", "min", "count")


ELEMENTS = {e.key: e for e in [
    Element("temp", "기온", "temperature_c", "℃", palette="temp", stats=("mean", "max", "min", "count")),
    Element("dewpoint", "이슬점온도", "dewpoint_c", "℃", palette="temp"),
    Element("humidity", "습도", "humidity", "%", decimals=0, palette="humid"),
    Element("wind", "풍속", "wind_speed_kt", "kt", decimals=1, palette="wind", default_stat="mean"),
    Element("wind_ms", "풍속(m/s)", "wind_speed_kt", "m/s", scale=0.514444, palette="wind"),
    Element("gust", "돌풍", "gust_kt", "kt", decimals=0, palette="wind", default_stat="max"),
    Element("vis", "시정", "visibility_m", "km", scale=0.001, palette="vis"),
    Element("ceiling", "운고", "ceiling_ft", "ft", decimals=0, palette="vis"),
    Element("qnh", "기압(QNH)", "qnh_inhg", "hPa", scale=33.8639, decimals=1, palette="pres"),
    Element("precip", "강수량", "precip_mm", "mm", palette="rain", default_stat="sum",
            stats=("sum", "mean", "max", "count")),
]}

STAT_LABEL = {"mean": "평균", "max": "최대", "min": "최소", "sum": "합계", "count": "자료수"}
AGG = {"mean": Avg, "max": Max, "min": Min, "sum": Sum, "count": Count}
GROUPS = {"AF": "공군기지", "CIVIL": "민간공항", "KMA": "기상청"}
DEFAULT_GROUPS = ("AF", "CIVIL")  # 항공기상관측


class PeriodError(ValueError):
    pass


def _d(text, name):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise PeriodError(f"{name} 날짜가 올바르지 않습니다.")


def parse_period(mode, params):
    """(시작일, 종료일, 설명) — 종료일 포함, KST 날짜."""
    if mode == "day":
        d = _d(params.get("date"), "일")
        return d, d, f"{d:%Y.%m.%d.}"
    if mode == "month":
        try:
            y, m = (int(x) for x in str(params.get("month", "")).split("-"))
            first = date(y, m, 1)
        except (TypeError, ValueError):
            raise PeriodError("월 형식이 올바르지 않습니다(예: 2026-11).")
        return first, date(y, m, calendar.monthrange(y, m)[1]), f"{y}년 {m}월"
    if mode == "range":
        a, b = _d(params.get("start"), "시작"), _d(params.get("end"), "종료")
        if a > b:
            raise PeriodError("시작일이 종료일보다 늦습니다.")
        if (b - a).days + 1 > MAX_DAYS:
            raise PeriodError(f"기간은 최대 {MAX_DAYS}일까지 설정할 수 있습니다.")
        return a, b, f"{a:%Y.%m.%d.} ~ {b:%Y.%m.%d.}"
    raise PeriodError("기간 종류가 올바르지 않습니다.")


def _utc_range(start, end):
    lo = datetime.combine(start, time.min, tzinfo=KST).astimezone(dt_tz.utc)
    hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=KST).astimezone(dt_tz.utc)
    return lo, hi


def _base_qs(start, end, groups):
    lo, hi = _utc_range(start, end)
    return (Observation.objects.filter(obs_time__gte=lo, obs_time__lt=hi, station__branch__in=groups)
            .exclude(qc_flag="fail"))


def coverage():
    """DB 에 있는 자료의 KST 날짜 범위."""
    agg = Observation.objects.aggregate(a=Min("obs_time"), b=Max("obs_time"))
    if not agg["a"]:
        return None
    return agg["a"].astimezone(KST).date(), agg["b"].astimezone(KST).date()


def _val(v, el):
    return None if v is None else round(v * el.scale, 4)


def station_stats(element, stat, start, end, groups=DEFAULT_GROUPS):
    """지점별 통계 [{code,name,icao,branch,lat,lon,value,count}] 과 전체 요약."""
    el = ELEMENTS[element]
    if stat not in el.stats:
        raise PeriodError(f"{el.label} 은(는) {STAT_LABEL.get(stat, stat)} 통계를 낼 수 없습니다.")
    groups = [g for g in groups if g in GROUPS] or list(DEFAULT_GROUPS)
    rows = (_base_qs(start, end, groups).values("station_id")
            .annotate(v=AGG[stat](el.field), n=Count(el.field)))
    by_station = {r["station_id"]: r for r in rows}
    out = []
    for s in Station.objects.filter(branch__in=groups).order_by("name"):
        r = by_station.get(s.id)
        n = r["n"] if r else 0
        value = None
        if r and n:
            value = r["v"] if stat == "count" else _val(r["v"], el)
        out.append({"code": s.code, "name": s.name, "icao": s.icao, "branch": s.branch, "lat": s.lat, "lon": s.lon,
                    "value": value, "count": n})
    vals = [x for x in out if x["value"] is not None]
    summary = None
    if vals:
        hi, lo = max(vals, key=lambda x: x["value"]), min(vals, key=lambda x: x["value"])
        summary = {"max": {"name": hi["name"], "value": hi["value"]}, "min": {"name": lo["name"], "value": lo["value"]},
                   "mean": round(sum(x["value"] for x in vals) / len(vals), 3), "stations": len(vals),
                   "records": sum(x["count"] for x in vals)}
    return out, summary


def station_series(element, stat, code, start, end):
    """한 지점의 일별 통계 [{date, value, count}] (KST 날짜, 자료 없는 날은 value=None)."""
    el = ELEMENTS[element]
    if stat not in el.stats:
        raise PeriodError("통계 종류가 올바르지 않습니다.")
    station = Station.objects.filter(code=code).first()
    if station is None:
        raise PeriodError("지점을 찾을 수 없습니다.")
    rows = (_base_qs(start, end, [station.branch]).filter(station=station)
            .annotate(day=TruncDate("obs_time", tzinfo=KST)).values("day")
            .annotate(v=AGG[stat](el.field), n=Count(el.field)).order_by("day"))
    got = {r["day"]: r for r in rows}
    series, day = [], start
    while day <= end:
        r = got.get(day)
        v = None
        if r and r["n"]:
            v = r["v"] if stat == "count" else _val(r["v"], el)
        series.append({"date": day.isoformat(), "value": v, "count": r["n"] if r else 0})
        day += timedelta(days=1)
    return station, series
