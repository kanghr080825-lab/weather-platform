"""기상통계 화면 4종: 조건별통계 · 기온분석 · 강수량 분석 · 다중지점 통계.

메뉴 구성은 기상청 기후통계분석(data.kma.go.kr 통계분석 > 조건별통계·기온분석·강수량분석·다중지점통계)을 참고했다.
자료는 합성 일 기후자료(DailyClimate)이며, 모든 화면은 ?format=csv 로 표를 내려받을 수 있다.
"""
import csv

from django.http import HttpResponse, QueryDict
from django.shortcuts import render
from django.utils.http import urlencode

from core.charts import bar_line_chart, multi_line_chart

from . import stats
from .stats import num

DEFAULT_SINGLE = "KMA-108"  # 서울(기상청)
CONDITIONAL_DEFAULT = "stations=KMA-108&item1=ta_max&op1=ge&val1=33&join=AND"  # 첫 화면: 서울 폭염일
CONDITIONAL_HEADERS = ["지점", "일시", "평균기온(℃)", "최고기온(℃)", "최저기온(℃)", "일교차(℃)", "강수량(mm)",
                       "최대풍속(m/s)", "평균습도(%)", "일조시간(hr)"]
TEMP_LINE_COLORS = ("#4a5568", "#d0533f", "#3a6fd8")  # 평균, 최고, 최저


def _csv(name, headers, rows):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    resp.write("﻿")  # 엑셀에서 한글이 깨지지 않도록 BOM 을 붙인다
    writer = csv.writer(resp)
    writer.writerow(headers)
    writer.writerows(rows)
    return resp


def _table(headers, rows, total_last=False):
    return {"headers": headers, "rows": rows, "total_last": total_last}


def _tile(label, value, unit, sub=""):
    if isinstance(value, float) and abs(value) >= 1000:
        value = f"{value:,.1f}"
    elif isinstance(value, int) and abs(value) >= 1000:
        value = f"{value:,}"
    return {"label": label, "value": "-" if value is None else value, "unit": unit, "sub": sub}


def _date_text(row, key="date"):
    return f"{row[key]:%Y-%m-%d}" if row else ""


def _year_options(first, last):
    return list(range(first.year, last.year + 1))


def _conditional_row(r):
    return [r.station.name, r.date.isoformat(), r.ta_avg, r.ta_max, r.ta_min, r.dtr, r.rn_day,
            r.ws_max, r.hm_avg, r.ss_hr]


def _presets(stations, sy, ey, mf, mt):
    base = [("stations", s.code) for s in stations] + [("sy", sy), ("ey", ey), ("mf", mf), ("mt", mt), ("join", "AND")]
    return [(label, desc, "?" + urlencode(base + [("item1", item), ("op1", op), ("val1", value)]))
            for label, desc, item, op, value in stats.PRESETS]


def conditional(request):
    """조건별통계: 지점·기간·조건(최대 3개)을 모두 또는 하나라도 만족하는 날을 찾는다."""
    params = request.GET or QueryDict(CONDITIONAL_DEFAULT)
    first, last = stats.data_bounds()
    stations, notes = stats.pick_stations(params, multi=True, default_codes=[DEFAULT_SINGLE])
    sy, ey, start, end = stats.year_range(params, first, last, default_start=first.year)
    mf, mt = stats.month_range(params)
    slots, conds = stats.parse_conditions(params)
    join = params.get("join") if params.get("join") in stats.JOINS else "AND"
    res = stats.conditional_search(stations, start, end, mf, mt, conds, join)

    if request.GET.get("format") == "csv":
        return _csv("climate_conditional", CONDITIONAL_HEADERS,
                    (_conditional_row(r) for r in res["hit"].iterator()))

    table_rows = [_conditional_row(r) for r in res["hit"][:stats.TABLE_LIMIT]]
    year_range = range(sy, ey + 1)
    chart = bar_line_chart([str(y) for y in year_range], [res["year_counts"].get(y, 0) for y in year_range],
                           bar_name="해당 일수", width=900) if conds else ""
    station_table = _table(["지점", "해당 일수", "기간 내 일수", "비율(%)"],
                           [[s.name, hit, base, num(100 * hit / base) if base else None]
                            for s, hit, base in res["station_rows"]])
    csv_params = params.copy()
    csv_params["format"] = "csv"
    return render(request, "climate/conditional.html", {
        "station_groups": stats.station_groups(),
        "first": first, "last": last, "years": _year_options(first, last), "months": range(1, 13),
        "stations": stations, "selected_codes": [s.code for s in stations],
        "sy": sy, "ey": ey, "mf": mf, "mt": mt, "join": join, "joins": stats.JOINS,
        "slots": slots, "item_groups": stats.ITEM_GROUPS,
        "op_choices": [(k, sym) for k, (sym, _) in stats.OPS.items()],
        "has_conditions": bool(conds), "notes": notes,
        "total_days": res["total_days"], "hit_days": res["hit_days"], "rate": res["rate"],
        "chart": chart, "station_table": station_table,
        "table": _table(CONDITIONAL_HEADERS, table_rows),
        "table_limit": stats.TABLE_LIMIT,
        "truncated": res["hit_days"] > stats.TABLE_LIMIT,
        "presets": _presets(stations, sy, ey, mf, mt),
        "csv_url": "?" + csv_params.urlencode(),
    })


def temperature(request):
    """기온분석: 일·월·연 단위 평균·최고·최저 기온 추이와 일평균기온 분포."""
    params = request.GET
    first, last = stats.data_bounds()
    stations, notes = stats.pick_stations(params, multi=False, default_codes=[DEFAULT_SINGLE])
    station = stations[0]
    unit = stats.unit_of(params, "month")
    sd, ed, note = stats.day_range(params, first, last)
    sy, ey, start, end = stats.year_range(params, first, last, default_start=max(first.year, last.year - 9))
    if unit == "day":
        start, end = sd, ed
        if note:
            notes.append(note)
    rep = stats.temperature_report(station, unit, start, end)
    rows, summary = rep["rows"], rep["summary"]

    labels = [r["label"] for r in rows]
    if unit == "day":
        names, headers = ("평균기온", "최고기온", "최저기온"), ["일시", "평균기온(℃)", "최고기온(℃)", "최저기온(℃)", "일교차(℃)"]
        table_rows = [[r["label"], num(r["t_avg"]), num(r["t_max"]), num(r["t_min"]), num(r["t_dtr"])] for r in rows]
    else:
        names = ("평균기온", "평균최고기온", "평균최저기온")
        headers = ["기간", "평균기온(℃)", "평균최고기온(℃)", "평균최저기온(℃)", "최고기온 극값(℃)", "최저기온 극값(℃)",
                   "평균 일교차(℃)"]
        table_rows = [[r["label"], num(r["t_avg"]), num(r["t_max"]), num(r["t_min"]), num(r["t_hi"]), num(r["t_lo"]),
                       num(r["t_dtr"])] for r in rows]
    if request.GET.get("format") == "csv":
        return _csv("climate_temperature", headers, table_rows)

    series = [(names[0], TEMP_LINE_COLORS[0], [num(r["t_avg"]) for r in rows]),
              (names[1], TEMP_LINE_COLORS[1], [num(r["t_max"]) for r in rows]),
              (names[2], TEMP_LINE_COLORS[2], [num(r["t_min"]) for r in rows])]
    hi, lo = rep["hi"], rep["lo"]
    tiles = [
        _tile("분석 일수", summary["n"], "일", f"{start:%Y-%m-%d} ~ {end:%Y-%m-%d}"),
        _tile("기간 평균기온", num(summary["avg"]), "℃"),
        _tile("최고기온 (극값)", num(hi["ta_max"]) if hi else None, "℃", _date_text(hi)),
        _tile("최저기온 (극값)", num(lo["ta_min"]) if lo else None, "℃", _date_text(lo)),
        _tile("평균 일교차", num(summary["dtr"]), "℃"),
    ]
    return render(request, "climate/temperature.html", {
        "station_groups": stats.station_groups(),
        "first": first, "last": last, "years": _year_options(first, last), "units": stats.UNITS,
        "station": station, "unit": unit, "unit_name": stats.UNIT_NAMES[unit],
        "sy": sy, "ey": ey, "sd": sd, "ed": ed, "notes": notes, "tiles": tiles,
        "chart": multi_line_chart(labels, series, width=900, end_labels=False) if rows else "",
        "hist_chart": bar_line_chart([c for c, _ in rep["hist"]], [n for _, n in rep["hist"]],
                                     bar_name="일수", width=600),
        "table": _table(headers, table_rows),
        "csv_url": "?" + _csv_query(params),
    })


def precipitation(request):
    """강수량 분석: 일·월·연 강수량과 강수일수, 월별 평년(평균) 강수량, 호우 상위일."""
    params = request.GET
    first, last = stats.data_bounds()
    stations, notes = stats.pick_stations(params, multi=False, default_codes=[DEFAULT_SINGLE])
    station = stations[0]
    unit = stats.unit_of(params, "month")
    sd, ed, note = stats.day_range(params, first, last)
    sy, ey, start, end = stats.year_range(params, first, last, default_start=max(first.year, last.year - 9))
    if unit == "day":
        start, end = sd, ed
        if note:
            notes.append(note)
    rep = stats.precipitation_report(station, unit, start, end)
    rows, summary = rep["rows"], rep["summary"]
    labels = [r["label"] for r in rows]

    if unit == "day":
        headers = ["일시", "일강수량(mm)", "1시간최다강수량(mm)"]
        table_rows = [[r["label"], num(r["p_sum"]), num(r["p_hr"])] for r in rows]
        chart = bar_line_chart(labels, [num(r["p_sum"]) for r in rows], bar_name="일강수량(mm)", width=900)
    else:
        headers = ["기간", "강수량 합계(mm)", "강수일수(일)", "일최다강수량(mm)", "1시간최다강수량(mm)"]
        table_rows = [[r["label"], num(r["p_sum"]), r["p_days"], num(r["p_max"]), num(r["p_hr"])] for r in rows]
        chart = bar_line_chart(labels, [num(r["p_sum"]) for r in rows], line=[r["p_days"] for r in rows],
                               bar_name="강수량(mm)", line_name="강수일수(일)", width=900)
    if request.GET.get("format") == "csv":
        return _csv("climate_precipitation", headers, table_rows)

    top, hr = rep["top"], rep["hr"]
    annual = num(summary["total"] / rep["span_years"]) if rep["span_years"] >= 1 and summary["total"] is not None else None
    tiles = [
        _tile("기간 강수량 합계", num(summary["total"]), "mm", f"{start:%Y-%m-%d} ~ {end:%Y-%m-%d}"),
        _tile("연평균 강수량", annual, "mm", "1년 이상 기간에서 계산" if annual is None else "기간 합계 ÷ 연수"),
        _tile("강수일수", summary["days"], "일", "일강수량 0.1mm 이상"),
        _tile("일최다강수량", num(top[0]["rn_day"]) if top else None, "mm", _date_text(top[0]) if top else ""),
        _tile("1시간최다강수량", num(hr["rn_max1h"]) if hr else None, "mm", _date_text(hr)),
    ]
    clim = rep["climatology"]
    return render(request, "climate/precipitation.html", {
        "station_groups": stats.station_groups(),
        "first": first, "last": last, "years": _year_options(first, last), "units": stats.UNITS,
        "station": station, "unit": unit, "unit_name": stats.UNIT_NAMES[unit],
        "sy": sy, "ey": ey, "sd": sd, "ed": ed, "notes": notes, "tiles": tiles,
        "chart": chart if rows else "",
        "clim_chart": bar_line_chart([f"{m}월" for m in range(1, 13)], clim, bar_name="월 평균 강수량(mm)", width=900)
        if clim and any(v is not None for v in clim) else "",
        "top_table": _table(["순위", "일시", "일강수량(mm)"],
                            [[i + 1, _date_text(t), num(t["rn_day"])] for i, t in enumerate(top)]),
        "table": _table(headers, table_rows),
        "csv_url": "?" + _csv_query(params),
    })


def multi(request):
    """다중지점 통계: 여러 지점의 기간 통계를 한 표에서 비교하고, 연도별 추이를 겹쳐 본다."""
    params = request.GET
    first, last = stats.data_bounds()
    stations, notes = stats.pick_stations(params, multi=True, default_codes=stats.MULTI_DEFAULT)
    sy, ey, start, end = stats.year_range(params, first, last, default_start=max(first.year, last.year - 9))
    element = params.get("element") if params.get("element") in stats.MULTI_ELEMENTS else "ta_avg"
    report = None
    if len(stations) < stats.MIN_MULTI:
        notes.append(f"다중지점 통계는 지점을 {stats.MIN_MULTI}곳 이상 선택해야 합니다.")
    else:
        report = stats.multi_report(stations, sy, ey, start, end, element)

    headers = ["지점"] + [f"{name}({unit})" for name, unit, _, _ in stats.MULTI_COLUMNS]
    table_rows = []
    if report:
        table_rows = [[st.name] + cells for st, cells in report["rows"]]
        table_rows.append(["최대-최소 차"] + report["diff"])
    if request.GET.get("format") == "csv":
        return _csv("climate_multi", headers, table_rows)

    return render(request, "climate/multi.html", {
        "station_groups": stats.station_groups(),
        "first": first, "last": last, "years": _year_options(first, last),
        "stations": stations, "selected_codes": [s.code for s in stations],
        "sy": sy, "ey": ey, "element": element,
        "element_options": [(k, v[0]) for k, v in stats.MULTI_ELEMENTS.items()],
        "notes": notes, "report": report,
        "chart": multi_line_chart(report["years"], report["series"], width=900) if report else "",
        "table": _table(headers, table_rows, total_last=bool(report)),
        "csv_url": "?" + _csv_query(params),
    })


def _csv_query(params):
    q = params.copy()
    q["format"] = "csv"
    return q.urlencode()
