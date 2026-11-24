"""기상통계 계산: 지점·기간·조건 해석과 집계.

기상청 기후통계분석(조건별통계 · 기온분석 · 강수량분석 · 다중지점통계)의 검색 항목을 따르되,
자료는 DailyClimate(지점별 일 자료)에서 바로 집계한다. 화면(views)은 여기서 돌려준 값을 그대로 그린다.
"""
import math
import operator
from datetime import date, timedelta
from functools import reduce

from django.db.models import Avg, Count, Max, Min, Q, Sum
from django.db.models.functions import ExtractMonth, ExtractYear

from core.models import Branch, Station

from .models import DailyClimate

# 조건별통계에서 고를 수 있는 항목: (그룹, [(필드, 이름, 단위)])
ITEM_GROUPS = [
    ("기온", [("ta_avg", "평균기온", "℃"), ("ta_max", "최고기온", "℃"), ("ta_min", "최저기온", "℃"), ("dtr", "일교차", "℃")]),
    ("강수량", [("rn_day", "일강수량", "mm"), ("rn_max1h", "1시간최다강수량", "mm")]),
    ("바람", [("ws_avg", "평균풍속", "m/s"), ("ws_max", "최대풍속", "m/s"), ("ws_gust", "최대순간풍속", "m/s")]),
    ("습도", [("hm_avg", "평균습도", "%"), ("hm_min", "최저습도", "%")]),
    ("일조", [("ss_hr", "일조시간", "hr")]),
]
ITEMS = {key: (name, unit) for _, items in ITEM_GROUPS for key, name, unit in items}
OPS = {"ge": ("≥", "__gte"), "le": ("≤", "__lte"), "gt": (">", "__gt"), "lt": ("<", "__lt"), "eq": ("=", "")}
JOINS = ("AND", "OR")
UNITS = [("day", "일"), ("month", "월"), ("year", "연")]
UNIT_NAMES = dict(UNITS)
CONDITION_SLOTS = 3
MAX_DAYS = 366  # 일 자료 한 번에 조회하는 최대 기간
MIN_MULTI, MAX_MULTI = 2, 8
TABLE_LIMIT = 300  # 화면 표의 최대 행 수 (CSV 는 전체)
RAIN_DAY_MM = 0.1  # 강수일 기준: 일강수량 0.1mm 이상
MULTI_DEFAULT = ["KMA-108", "KMA-133", "K-59", "CJU"]
COLORS = ["#d0533f", "#3a6fd8", "#5b8c3a", "#8e5bd6", "#e0a100", "#1d9a9a", "#b4544b", "#4a5568"]
TEMP_EDGES = [-10, -5, 0, 5, 10, 15, 20, 25]  # 일평균기온 분포 계급 경계

# 조건별통계 바로가기 (기상현상일수 기준값)
PRESETS = [
    ("폭염일", "일최고기온 33℃ 이상", "ta_max", "ge", 33),
    ("열대야", "일최저기온 25℃ 이상", "ta_min", "ge", 25),
    ("한파일", "일최저기온 -12℃ 이하", "ta_min", "le", -12),
    ("강수일", "일강수량 0.1mm 이상", "rn_day", "ge", 0.1),
    ("호우일", "일강수량 80mm 이상", "rn_day", "ge", 80),
]

# 다중지점 통계 요소: 이름, 단위, 연 집계 방식(평균/합계)
MULTI_ELEMENTS = {
    "ta_avg": ("평균기온", "℃", "avg"),
    "ta_max": ("평균최고기온", "℃", "avg"),
    "ta_min": ("평균최저기온", "℃", "avg"),
    "rn_day": ("강수량(연 합계)", "mm", "sum"),
    "ws_avg": ("평균풍속", "m/s", "avg"),
    "hm_avg": ("평균습도", "%", "avg"),
    "ss_hr": ("일조시간(연 합계)", "hr", "sum"),
}
# 다중지점 통계 표 열: (이름, 단위, 집계 키, 연 환산 여부)
MULTI_COLUMNS = [
    ("평균기온", "℃", "a_tavg", False),
    ("평균최고기온", "℃", "a_tmax", False),
    ("평균최저기온", "℃", "a_tmin", False),
    ("최고기온", "℃", "hi", False),
    ("최저기온", "℃", "lo", False),
    ("연평균 강수량", "mm", "rain", True),
    ("연 강수일수", "일", "rain_days", True),
    ("일최다강수량", "mm", "rain_max", False),
    ("평균풍속", "m/s", "a_ws", False),
    ("최대순간풍속", "m/s", "gust", False),
    ("평균습도", "%", "a_hm", False),
    ("연평균 일조시간", "hr", "sun", True),
]
MULTI_AGGS = {
    "a_tavg": Avg("ta_avg"), "a_tmax": Avg("ta_max"), "a_tmin": Avg("ta_min"),
    "hi": Max("ta_max"), "lo": Min("ta_min"),
    "rain": Sum("rn_day"), "rain_days": Count("id", filter=Q(rn_day__gte=RAIN_DAY_MM)), "rain_max": Max("rn_day"),
    "a_ws": Avg("ws_avg"), "gust": Max("ws_gust"), "a_hm": Avg("hm_avg"), "sun": Sum("ss_hr"),
}
TEMP_AGGS = {"t_avg": Avg("ta_avg"), "t_max": Avg("ta_max"), "t_min": Avg("ta_min"),
             "t_hi": Max("ta_max"), "t_lo": Min("ta_min"), "t_dtr": Avg("dtr")}
PRECIP_AGGS = {"p_sum": Sum("rn_day"), "p_days": Count("id", filter=Q(rn_day__gte=RAIN_DAY_MM)),
               "p_max": Max("rn_day"), "p_hr": Max("rn_max1h")}


# ---------- 입력 해석 ----------

def _int(value, default, lo, hi):
    try:
        v = int(value)
    except (TypeError, ValueError):
        v = default
    return min(max(v, lo), hi)


def _float(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _date(value):
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return None


def num(value, nd=1):
    """표·차트용 반올림. 값이 없으면 None."""
    return None if value is None else round(value, nd)


def data_bounds():
    """자료가 있는 첫날·마지막 날. 자료가 없으면 기본 기간(1991~2025)."""
    agg = DailyClimate.objects.aggregate(first=Min("date"), last=Max("date"))
    return agg["first"] or date(1991, 1, 1), agg["last"] or date(2025, 12, 31)


def selectable_stations():
    """기상통계 조회 대상 지점 (북한 GTS 지점 제외). 소속 순서 → 이름 순."""
    order = {code: i for i, (code, _) in enumerate(Branch.choices)}
    stations = Station.objects.exclude(branch=Branch.GTS)
    return sorted(stations, key=lambda s: (order.get(s.branch, 99), s.name))


def station_groups():
    """선택 목록용 [(소속 이름, [지점...])]."""
    stations = selectable_stations()
    groups = []
    for code, label in Branch.choices:
        items = [s for s in stations if s.branch == code]
        if items:
            groups.append((label, items))
    return groups


def pick_stations(params, multi, default_codes):
    """선택한 지점(순서 유지). 아무것도 고르지 않았으면 기본 지점을 쓴다. 반환: (지점 목록, 안내 문구 목록)."""
    found = {s.code: s for s in selectable_stations()}
    codes = params.getlist("stations") if multi else [params.get("station", "")]
    picked = []
    for code in codes:
        if code in found and found[code] not in picked:
            picked.append(found[code])
    notes = []
    if not picked:
        picked = [found[c] for c in default_codes if c in found] or list(found.values())[:1]
    if multi and len(picked) > MAX_MULTI:
        notes.append(f"지점은 최대 {MAX_MULTI}곳까지 비교합니다. 앞의 {MAX_MULTI}곳만 표시합니다.")
        picked = picked[:MAX_MULTI]
    return picked, notes


def year_range(params, first, last, default_start):
    """연도 범위 (sy~ey). 반환: (sy, ey, 시작일, 종료일)."""
    sy = _int(params.get("sy"), default_start, first.year, last.year)
    ey = _int(params.get("ey"), last.year, first.year, last.year)
    if sy > ey:
        sy, ey = ey, sy
    return sy, ey, date(sy, 1, 1), date(ey, 12, 31)


def day_range(params, first, last):
    """일 자료 기간 (sd~ed). 최대 MAX_DAYS 일. 반환: (시작일, 종료일, 안내 문구)."""
    ed = min(max(_date(params.get("ed")) or last, first), last)
    sd = min(max(_date(params.get("sd")) or max(first, last - timedelta(days=364)), first), last)
    if sd > ed:
        sd, ed = ed, sd
    note = None
    if (ed - sd).days + 1 > MAX_DAYS:
        ed = sd + timedelta(days=MAX_DAYS - 1)
        note = f"일 자료는 한 번에 {MAX_DAYS}일까지 조회합니다. 종료일을 {ed:%Y-%m-%d}로 조정했습니다."
    return sd, ed, note


def unit_of(params, default="month"):
    unit = params.get("unit", default)
    return unit if unit in UNIT_NAMES else default


def month_range(params):
    """월 범위 (mf~mt). mf 가 mt 보다 크면 겨울철처럼 연말을 넘기는 범위로 본다."""
    return _int(params.get("mf"), 1, 1, 12), _int(params.get("mt"), 12, 1, 12)


def _month_q(mf, mt):
    if mf == 1 and mt == 12:
        return None
    if mf <= mt:
        return Q(date__month__gte=mf, date__month__lte=mt)
    return Q(date__month__gte=mf) | Q(date__month__lte=mt)


def parse_conditions(params):
    """조건 슬롯 3개. 반환: (화면 재표시용 슬롯 목록, 실제 적용 조건 목록)."""
    slots, conds = [], []
    for no in range(1, CONDITION_SLOTS + 1):
        item = params.get(f"item{no}", "")
        op = params.get(f"op{no}", "ge")
        op = op if op in OPS else "ge"
        raw = params.get(f"val{no}", "")
        item = item if item in ITEMS else ""
        slots.append({"no": no, "item": item, "op": op, "val": raw})
        value = _float(raw)
        if item and value is not None:
            conds.append({"item": item, "op": op, "value": value})
    return slots, conds


def _condition_q(conds, join):
    parts = [Q(**{f"{c['item']}{OPS[c['op']][1]}": c["value"]}) for c in conds]
    if not parts:
        return None
    return reduce(operator.or_ if join == "OR" else operator.and_, parts)


# ---------- 조건별통계 ----------

def conditional_search(stations, start, end, mf, mt, conds, join):
    """조건을 모두(AND) 또는 하나라도(OR) 만족하는 날을 찾는다. 반환: 집계 값과 해당일 쿼리셋."""
    base = DailyClimate.objects.filter(station__in=stations, date__gte=start, date__lte=end)
    month_q = _month_q(mf, mt)
    if month_q is not None:
        base = base.filter(month_q)
    cond_q = _condition_q(conds, join)
    hit = base.filter(cond_q) if cond_q is not None else base.none()

    total_days, hit_days = base.count(), hit.count()
    year_counts = {r["y"]: r["n"] for r in
                   hit.annotate(y=ExtractYear("date")).values("y").annotate(n=Count("id")).order_by()}
    hit_by_station = {r["station_id"]: r["n"] for r in
                      hit.values("station_id").annotate(n=Count("id")).order_by()}
    base_by_station = {r["station_id"]: r["n"] for r in
                       base.values("station_id").annotate(n=Count("id")).order_by()}
    return {
        "total_days": total_days,
        "hit_days": hit_days,
        "rate": num(100 * hit_days / total_days) if total_days else 0,
        "year_counts": year_counts,
        "station_rows": [(s, hit_by_station.get(s.id, 0), base_by_station.get(s.id, 0)) for s in stations],
        "hit": hit.select_related("station").order_by("date", "station__code"),
    }


def histogram(qs, field, edges):
    """edges 로 나눈 계급별 일수. 첫 계급은 '미만', 마지막 계급은 '이상'."""
    lows, highs = [None] + list(edges), list(edges) + [None]
    labels, aggs = [], {}
    for i, (lo, hi) in enumerate(zip(lows, highs)):
        cond = Q()
        if lo is not None:
            cond &= Q(**{f"{field}__gte": lo})
        if hi is not None:
            cond &= Q(**{f"{field}__lt": hi})
        aggs[f"b{i}"] = Count("id", filter=cond)
        if lo is None:
            labels.append(f"{hi}℃ 미만")
        elif hi is None:
            labels.append(f"{lo}℃ 이상")
        else:
            labels.append(f"{lo}~{hi}℃")
    counts = qs.aggregate(**aggs)
    return [(label, counts[f"b{i}"]) for i, label in enumerate(labels)]


# ---------- 기간별 집계 (기온·강수) ----------

def period_rows(qs, unit, aggs):
    """일·월·연 단위로 묶어 집계한 행 목록. 각 행은 {'label': 표시 이름, 집계 키...}."""
    if unit == "day":
        rows = qs.values("date").annotate(**aggs).order_by("date")
        return [{"label": r["date"].isoformat(), **r} for r in rows]
    if unit == "month":
        rows = (qs.annotate(y=ExtractYear("date"), m=ExtractMonth("date")).values("y", "m")
                .annotate(**aggs).order_by("y", "m"))
        return [{"label": f"{r['y']}-{r['m']:02d}", **r} for r in rows]
    rows = qs.annotate(y=ExtractYear("date")).values("y").annotate(**aggs).order_by("y")
    return [{"label": str(r["y"]), **r} for r in rows]


def temperature_report(station, unit, start, end):
    qs = DailyClimate.objects.filter(station=station, date__gte=start, date__lte=end)
    summary = qs.aggregate(avg=Avg("ta_avg"), dtr=Avg("dtr"), n=Count("id"))
    hi = qs.filter(ta_max__isnull=False).order_by("-ta_max", "date").values("date", "ta_max").first()
    lo = qs.filter(ta_min__isnull=False).order_by("ta_min", "date").values("date", "ta_min").first()
    return {
        "rows": period_rows(qs, unit, TEMP_AGGS),
        "summary": summary,
        "hi": hi,
        "lo": lo,
        "hist": histogram(qs, "ta_avg", TEMP_EDGES),
    }


def monthly_climatology(qs):
    """월별 평균 강수량: 연도별 월 합계를 연도끼리 평균한다 (자료가 있는 해만)."""
    rows = (qs.annotate(y=ExtractYear("date"), m=ExtractMonth("date")).values("y", "m")
            .annotate(total=Sum("rn_day")).order_by())
    sums, counts = [0.0] * 12, [0] * 12
    for r in rows:
        if r["total"] is not None:
            sums[r["m"] - 1] += r["total"]
            counts[r["m"] - 1] += 1
    return [num(s / c) if c else None for s, c in zip(sums, counts)]


def precipitation_report(station, unit, start, end):
    qs = DailyClimate.objects.filter(station=station, date__gte=start, date__lte=end)
    summary = qs.aggregate(total=Sum("rn_day"), days=Count("id", filter=Q(rn_day__gte=RAIN_DAY_MM)), n=Count("id"))
    span_years = ((end - start).days + 1) / 365.25
    top = list(qs.filter(rn_day__isnull=False).order_by("-rn_day", "date").values("date", "rn_day")[:10])
    hr = qs.filter(rn_max1h__isnull=False).order_by("-rn_max1h", "date").values("date", "rn_max1h").first()
    return {
        "rows": period_rows(qs, unit, PRECIP_AGGS),
        "summary": summary,
        "span_years": span_years,
        "top": top,
        "hr": hr,
        "climatology": monthly_climatology(qs) if unit != "day" else None,
    }


# ---------- 다중지점 통계 ----------

def multi_report(stations, sy, ey, start, end, element):
    """지점별 기간 통계표와 연도별 추이. 반환: 표 열 이름, 행, 차이 행, 연도별 계열."""
    years = list(range(sy, ey + 1))
    n_years = len(years)
    qs = DailyClimate.objects.filter(station__in=stations, date__gte=start, date__lte=end)

    label, unit, how = MULTI_ELEMENTS[element]
    agg = Avg(element) if how == "avg" else Sum(element)  # 요소 키는 DailyClimate 필드 이름과 같다
    per_year = {(r["station_id"], r["y"]): r["v"] for r in
                qs.annotate(y=ExtractYear("date")).values("station_id", "y").annotate(v=agg).order_by()}
    series = []
    for i, st in enumerate(stations):
        vals = [num(per_year.get((st.id, y))) for y in years]
        series.append((st.name, COLORS[i % len(COLORS)], vals))

    by_station = {r["station_id"]: r for r in qs.values("station_id").annotate(**MULTI_AGGS).order_by()}
    rows, diff_cols = [], [[] for _ in MULTI_COLUMNS]
    for st in stations:
        r = by_station.get(st.id)
        cells = []
        for j, (_, _, key, per_year_flag) in enumerate(MULTI_COLUMNS):
            v = None if r is None or r[key] is None else r[key] / (n_years if per_year_flag else 1)
            cells.append(num(v))
            if v is not None:
                diff_cols[j].append(v)
        rows.append((st, cells))
    diff = [num(max(c) - min(c)) if len(c) >= 2 else None for c in diff_cols]
    return {
        "element_label": f"{label}({unit})",
        "years": [str(y) for y in years],
        "series": series,
        "rows": rows,
        "diff": diff,
    }
