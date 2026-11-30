"""기후 분석: 공군 비행기지 12곳의 작전기상 기후 (집계 JSON 만 읽는다).

자료는 rokaf-opwx 의 `python -m opwx export-climate climate/data/airbase_climate.json` 으로 만든 집계표다.
별도 서버·pandas·plotly 없이 이 화면만으로 동작한다. 다른 화면의 대상 공항 목록과는 무관하다.
"""
import json
from functools import lru_cache
from pathlib import Path

from django.shortcuts import render
from django.utils.http import urlencode

from core.charts import chart_html, multi_line_chart, nice_max

DATA_FILE = Path(__file__).resolve().parent / "data" / "airbase_climate.json"
DEFAULT_BASE = "cheongju"
DEFAULT_HZ = ["hz_ts", "hz_lowvis", "hz_wind", "hz_snow"]
HZ_COLORS = {"hz_ts": "#7b3fbf", "hz_wind": "#2e9d4f", "hz_xwind": "#1a7f8e", "hz_lowvis": "#6b7785",
             "hz_lowceil": "#a0764a", "hz_heavyrain": "#3b6fd8", "hz_snow": "#5bb8e8", "hz_icing": "#d65fa5",
             "hz_heat": "#d6453d"}
STATE_COLORS = {"BLU": "#1f6fd1", "WHT": "#c9d1da", "GRN": "#2e9d4f", "YLO": "#f2c014", "AMB": "#f08c00",
                "RED": "#d62728"}
SPEED_COLORS = ["#cfe3f5", "#93c4e8", "#4f9bd6", "#f2c14e", "#ee8434", "#c8352c"]
METRICS = {"flyable_pct": "비행 가능률(%)", "flyable_day_pct": "주간 비행 가능률(%)", "ta_mean": "연평균 기온(℃)",
           "rn_total": "연강수량(mm)", "rn_max_1h": "최대 1시간 강수(mm)"}
MONTHS = [f"{m}월" for m in range(1, 13)]
SECTORS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
GOOD = [(200, 53, 44), (242, 193, 78), (46, 157, 91)]   # 낮음(나쁨) → 높음(좋음)
BAD = [(238, 242, 246), (238, 132, 52), (170, 30, 30)]  # 없음 → 많음


@lru_cache(maxsize=1)
def load():
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("bases") else None


def _mean(values):
    return sum(values) / len(values) if values else 0


def _shade(t, stops):
    """0~1 값을 색 목록 사이로 선형 보간."""
    t = min(max(t, 0), 1) * (len(stops) - 1)
    i = min(int(t), len(stops) - 2)
    return "#" + "".join(f"{round(a + (b - a) * (t - i)):02x}" for a, b in zip(stops[i], stops[i + 1]))


def _heat(base, key, label):
    rows = base["month_hour"][key]
    flat = [v for r in rows for v in r]
    lo, hi = (min(flat), 100) if key == "flyable" else (0, max(flat))
    stops = GOOD if key == "flyable" else BAD
    span = (hi - lo) or 1
    cells = [[m, h, _shade((v - lo) / span, stops), f"{m + 1}월 {h:02d}시 {label} {v:.1f}%"]
             for m, row in enumerate(rows) for h, v in enumerate(row)]
    bottom = [[_shade(i / 4, stops), f"{lo + (hi - lo) * i / 4:.1f}%"] for i in range(5)]
    return chart_html("grid", {"rows": MONTHS, "cols": [str(h) for h in range(24)], "cells": cells, "ch": 22,
                               "rowLabelW": 38, "colEvery": 3, "bottom": bottom}, f"월×시각 {label}")


def _colours(base, codes):
    bars = [[{"v": v, "color": STATE_COLORS.get(c, "#9aa5b1"), "title": f"{MONTHS[m]} {c} {v:.1f}%"}
             for c, v in zip(codes, row)] for m, row in enumerate(base["colours"])]
    return chart_html("stacked", {"labels": MONTHS, "bars": bars, "h": 260, "left": 42, "labelEvery": 1, "yMax": 100,
                                  "yTicks": [[v, f"{v}%"] for v in (0, 50, 100)],
                                  "legend": [[c, STATE_COLORS.get(c, "#9aa5b1"), "bar"] for c in codes]},
                      "월별 색상 등급 분포")


def _rose(base, season, bins):
    rose = base["rose"][season]
    totals = [sum(x) for x in rose["freq"]]
    top = max(range(len(SECTORS)), key=totals.__getitem__)
    return chart_html("rose", {
        "freq": rose["freq"], "fmax": nice_max(max(totals)), "titles": [f"{b} m/s" for b in bins],
        "legend": [[c, f"{b} m/s"] for c, b in zip(SPEED_COLORS, bins)],
        "dom": SECTORS[top], "calmLabel": f"{bins[0]} m/s 비율", "calm": sum(x[0] for x in rose["freq"]),
        "foot": f"{season} · {rose['n']:,}시간", "runway": base["runway"]}, f"{season} 바람장미")


def _summary(base):
    a = base["annual"]
    keys = ("flyable_pct", "flyable_day_pct", "hz_ts", "hz_lowvis", "hz_wind", "hz_snow", "ta_mean")
    return [round(_mean(a[k]), 1) for k in keys] + [f"{_mean(a['rn_total']):,.0f}"]


def _trend_line(years, values):
    ym, vm = _mean(years), _mean(values)
    var = sum((y - ym) ** 2 for y in years)
    slope = sum((y - ym) * (v - vm) for y, v in zip(years, values)) / var if var else 0
    return [vm + slope * (y - ym) for y in years]


def airbase(request):
    data = load()
    if data is None:
        return render(request, "climate/airbase.html", {"missing": True})
    g, hazards, bases = request.GET, data["hazards"], data["bases"]
    by_id = {b["id"]: b for b in bases}
    base = by_id.get(g.get("base")) or by_id.get(DEFAULT_BASE) or bases[0]
    inds = {"flyable": "비행 가능률", **hazards}
    ind = g.get("ind") if g.get("ind") in inds else "flyable"
    hz = [k for k in hazards if k in g.getlist("hz")] or DEFAULT_HZ
    metrics = {**METRICS, **{k: f"{v} 일수" for k, v in hazards.items()}}
    metric = g.get("metric") if g.get("metric") in metrics else "flyable_pct"
    season = g.get("season") if g.get("season") in data["seasons"] else "겨울"

    keep = [("ind", ind), *(("hz", k) for k in hz), ("metric", metric), ("season", season)]
    rows = [{"name": b["name"], "unit": b["unit"], "on": b is base, "cells": _summary(b),
             "url": "?" + urlencode([("base", b["id"]), *keep])} for b in bases]
    best = max(r["cells"][1] for r in rows)
    for r in rows:
        r["best"] = r["cells"][1] == best

    years, annual, t = base["years"], base["annual"], base["trends"][metric]
    tiles = [{"label": label, "value": f"{_mean(annual[key]):.1f}", "unit": unit} for label, key, unit in (
        ("연평균 비행 가능률(전시간)", "flyable_pct", "%"), ("주간(07–19시) 비행 가능률", "flyable_day_pct", "%"),
        ("연평균 뇌우일수", "hz_ts", "일"), ("연평균 저시정일수", "hz_lowvis", "일"),
        ("연평균 강풍일수", "hz_wind", "일"))]
    return render(request, "climate/airbase.html", {
        "base": base, "rows": rows, "tiles": tiles, "synthetic": any(b["source"] == "synthetic" for b in bases),
        "inds": inds, "ind": ind, "ind_label": inds[ind], "hazards": hazards, "hz": hz,
        "metrics": metrics, "metric": metric, "metric_label": metrics[metric],
        "seasons": data["seasons"], "season": season,
        "heat": _heat(base, ind, inds[ind]),
        "days": multi_line_chart(MONTHS, [(hazards[k], HZ_COLORS.get(k, "#5a6c80"), base["month_days"][k])
                                          for k in hz], height=260, end_labels=False, zero=True),
        "colours": _colours(base, data["colour_codes"]),
        "trend": multi_line_chart(years, [(metrics[metric], "#3b6fd8", annual[metric]),
                                          ("선형 추세", "#d6453d", _trend_line(years, annual[metric]))],
                                  height=260, end_labels=False),
        "trend_text": f"10년당 변화 {t['slope']:+.2f} · {base['n_years']}년 평균 {t['mean']:.2f} · p={t['p']:.3f} "
                      f"({'유의함' if t['p'] < 0.05 else '유의하지 않음'}, 기준 p<0.05)",
        "trend_table": {"headers": ["항목", "평균", "10년당", "유의"], "rows": [
            [metrics[m], f"{v['mean']:.1f}", f"{v['slope']:+.2f}", "●" if v["p"] < 0.05 else ""]
            for m, v in base["trends"].items() if m in metrics]},
        "rose": _rose(base, season, data["speed_bins"]),
    })
