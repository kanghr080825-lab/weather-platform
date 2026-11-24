"""관측 상황판 시각화 카탈로그 — 사용자가 카드마다 골라 보는 차트 16종.

자료: 플랫폼에 수집된 지상관측(기상청 ASOS · 공군 AMOS · 민간공항 METAR 형식, 시연은 합성 데이터).
차트는 데이터 스펙만 만들고 그리기는 static/js/rchart.js 가 칸 너비에 맞춰 한다(반응형).
지도형 차트는 통계청 시도 경계를 <symbol id="kr-base"> 로 한 번만 넣고 <use> 로 재사용한다.
"""
import json
import math
from collections import Counter, defaultdict
from functools import lru_cache
from statistics import mean

from django.conf import settings
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import escape
from django.utils.safestring import mark_safe

from . import charts

# ── 소형 지도 투영 (남한 본토 + 제주) ──
MW, ME, MS, MN = 124.9, 130.1, 33.0, 38.75
MK = math.cos(math.radians((MS + MN) / 2)) * 60


def mx(lon):
    return (lon - MW) * MK


def my(lat):
    return (MN - lat) * 60


MAP_W, MAP_H = round(mx(ME)), round(my(MS))

CAT_COLOR = {"VFR": "#2e9d5b", "MVFR": "#3b6fd8", "IFR": "#d6453d", "LIFR": "#b03fc0"}
CAT_DESC = {"VFR": "시정 8km↑·운고 3000ft↑", "MVFR": "시정 5~8km 또는 운고 1000~3000ft",
            "IFR": "시정 1.6~5km 또는 운고 500~1000ft", "LIFR": "시정 1.6km↓ 또는 운고 500ft↓"}
NAMES = "북 북북동 북동 동북동 동 동남동 남동 남남동 남 남남서 남서 서남서 서 서북서 북서 북북서".split()


@lru_cache(maxsize=1)
def base_map_symbol():
    """통계청 시도 경계 → 재사용 심볼(약간 단순화). 지도 차트가 <use href="#kr-base"> 로 쓴다."""
    path = settings.BASE_DIR / "static" / "data" / "kostat_provinces_2013.json"
    try:
        geo = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    out = []
    for f in geo["features"]:
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        d = []
        for poly in polys:
            for ring in poly:
                pts = ring[::3] + [ring[-1]] if len(ring) > 40 else ring
                if len(pts) >= 4:
                    d.append("M" + "L".join(f"{mx(x):.1f},{my(y):.1f}" for x, y in pts) + "Z")
        out.append(f'<path class="vm-prov" d="{"".join(d)}"><title>{escape(f["properties"]["name"])}</title></path>')
    return mark_safe(f'<svg class="vm-defs" width="0" height="0" aria-hidden="true">'
                     f'<symbol id="kr-base" viewBox="0 0 {MAP_W} {MAP_H}">{"".join(out)}</symbol></svg>')


def temp_color(t):
    stops = [(-5, (59, 111, 216)), (5, (47, 182, 163)), (12, (94, 176, 64)), (18, (240, 169, 46)), (25, (226, 87, 76))]
    if t <= stops[0][0]:
        c = stops[0][1]
    elif t >= stops[-1][0]:
        c = stops[-1][1]
    else:
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t <= t1:
                k = (t - t0) / (t1 - t0)
                c = tuple(round(a + (b - a) * k) for a, b in zip(c0, c1))
                break
    return "rgb({},{},{})".format(*c)


def wind_color(kt):
    return "#2fa3d6" if kt < 10 else "#2fb67a" if kt < 15 else "#f0a92e" if kt < 25 else "#e2574c" if kt < 35 else "#a43fc0"


def flight_cat(vis, cig):
    if vis is None and not cig:
        return None
    v, c = (vis if vis is not None else 99999), (cig or 99999)
    if v < 1600 or c < 500:
        return "LIFR"
    if v < 5000 or c < 1000:
        return "IFR"
    if v < 8000 or c < 3000:
        return "MVFR"
    return "VFR"


# ── 스펙 조각: 지도 표시 요소 (좌표는 지도 단위) ──
def pc(x, y, r, fill=None, cls=None, fo=None, stroke=None):
    return {"k": "c", "x": round(x, 1), "y": round(y, 1), "r": round(r, 1),
            "fill": fill, "cls": cls, "fo": fo, "stroke": stroke}


def pt(x, y, text, cls=None, anchor=None, fill=None):
    return {"k": "t", "x": round(x, 1), "y": round(y, 1), "text": text, "cls": cls, "anchor": anchor, "fill": fill}


def pl(x1, y1, x2, y2, stroke, sw=2, cap=None):
    return {"k": "l", "x1": round(x1, 1), "y1": round(y1, 1), "x2": round(x2, 1), "y2": round(y2, 1),
            "stroke": stroke, "sw": sw, "cap": cap}


def pp(points, fill):
    return {"k": "p", "pts": [[round(x, 1), round(y, 1)] for x, y in points], "fill": fill}


def mark(title, *items):
    return {"title": title, "items": list(items)}


def side_spec(legend, title, rows):
    """지도 오른쪽(또는 아래) 범례·순위 목록."""
    return {"title": title, "legend": [[c, label] for c, label in legend], "rows": [[n, v] for n, v in rows]}


def map_html(marks, side):
    return charts.chart_html("map", {"W": MAP_W, "H": MAP_H, "marks": marks, "side": side},
                             side["title"], extra_class="vmap-host")


def _xy(s):
    return mx(s.lon), my(s.lat)


def _short(name):
    """차트 라벨용 짧은 이름. 같은 도시의 기지와 구분되도록 기상청 관측소는 '(기)'."""
    return name.replace("(기상청)", "(기)")


# ── 공간분포 ──
def map_temp(latest, by_id):
    rows = sorted(((by_id[sid], o.temperature_c) for sid, o in latest.items() if o.temperature_c is not None),
                  key=lambda r: -r[1])
    if not rows:
        return ""
    marks = []
    for s, t in rows:
        x, y = _xy(s)
        marks.append(mark(f"{s.name} {t:g}℃", pc(x, y, 10, temp_color(t), "vm-dot"),
                          pt(x, y + 3.5, f"{t:.0f}", "vm-in", "middle")))
    legend = [(temp_color(v), f"{v}℃") for v in (0, 5, 10, 15, 20)]
    side = side_spec(legend, "최고 · 최저", [(_short(s.name), f"{t:g}℃") for s, t in rows[:3]]
                     + [(_short(s.name), f"{t:g}℃") for s, t in rows[-3:]])
    return map_html(marks, side)


def map_wind(latest, by_id):
    rows = [(by_id[sid], o) for sid, o in latest.items() if o.wind_speed_kt is not None]
    if not rows:
        return ""
    marks = []
    for s, o in rows:
        x, y = _xy(s)
        kt, gust = o.wind_speed_kt, o.gust_kt or 0
        th = math.radians((o.wind_dir or 0) + 180)  # 바람이 불어가는 방향
        L = min(8 + kt * 1.2, 34)
        tx, ty = x + math.sin(th) * L, y - math.cos(th) * L
        hx1, hy1 = tx - math.sin(th - .45) * 7, ty + math.cos(th - .45) * 7
        hx2, hy2 = tx - math.sin(th + .45) * 7, ty + math.cos(th + .45) * 7
        c = wind_color(max(kt, gust))
        title = f"{s.name} {o.wind_dir or 0:03d}° {kt:g}kt" + (f" G{gust:g}" if gust else "")
        marks.append(mark(title, pl(x, y, tx, ty, c, 2.6, "round"), pp([(tx, ty), (hx1, hy1), (hx2, hy2)], c),
                          pc(x, y, 2.6, None, "vm-base")))
    legend = [("#2fa3d6", "10kt 미만"), ("#2fb67a", "10~15kt"), ("#f0a92e", "15~25kt"), ("#e2574c", "25~35kt"), ("#a43fc0", "35kt 이상")]
    top = sorted(rows, key=lambda r: -max(r[1].wind_speed_kt, r[1].gust_kt or 0))[:5]
    side = side_spec(legend, "최대 풍속(돌풍)", [(_short(s.name), f"{o.wind_speed_kt:g}" + (f"G{o.gust_kt:g}" if o.gust_kt else "") + "kt")
                                             for s, o in top])
    return map_html(marks, side)


def map_flightcat(latest, by_id):
    rows = [(by_id[sid], flight_cat(o.visibility_m, o.ceiling_ft), o) for sid, o in latest.items()]
    rows = [r for r in rows if r[1]]
    if not rows:
        return ""
    marks = []
    for s, c, o in rows:
        x, y = _xy(s)
        title = f"{s.name} {c} · 시정 {o.visibility_m or 0:,.0f}m · 운고 {o.ceiling_ft or '-'}ft"
        marks.append(mark(title, pc(x, y, 7.5, CAT_COLOR[c], "vm-dot")))
    cnt = Counter(c for _, c, _ in rows)
    legend = [(CAT_COLOR[k], f"{k} {cnt.get(k, 0)}개소") for k in CAT_COLOR]
    bad = sorted((r for r in rows if r[1] != "VFR"), key=lambda r: list(CAT_COLOR).index(r[1]), reverse=True)[:5]
    side = side_spec(legend, "VFR 미만 지점", [(_short(s.name), c) for s, c, _ in bad] or [("전 지점", "VFR")])
    return map_html(marks, side)


def map_rain(window, by_id):
    tot = defaultdict(float)
    for o in window:
        tot[o.station_id] += o.precip_mm or 0
    if not tot:
        return ""
    marks = []
    for sid, mm in tot.items():
        s = by_id[sid]
        x, y = _xy(s)
        if mm <= 0:
            marks.append(mark(f"{s.name} 0mm", pc(x, y, 2.5, None, "vm-base")))
            continue
        r = min(5 + math.sqrt(mm) * 3, 24)
        marks.append(mark(f"{s.name} {mm:.1f}mm",
                          pc(x, y, r, "#2f86e0", None, fo=.45, stroke="#2f86e0"),
                          pt(x, y + 3.5, f"{mm:.0f}", "vm-in dark", "middle")))
    top = sorted(((by_id[sid], mm) for sid, mm in tot.items() if mm > 0), key=lambda r: -r[1])[:5]
    legend = [("#2f86e0", "원 크기 = 24시간 누적(mm)")]
    side = side_spec(legend, "누적 강수 상위", [(_short(s.name), f"{mm:.1f}mm") for s, mm in top] or [("강수 없음", "-")])
    return map_html(marks, side)


# ── 그래프 ──
def wind_rose(window):
    sectors = [[0, 0, 0] for _ in range(16)]
    calm = total = 0
    for o in window:
        if o.wind_speed_kt is None:
            continue
        total += 1
        if o.wind_speed_kt < 1 or o.wind_dir is None:
            calm += 1
            continue
        k = 0 if o.wind_speed_kt < 10 else 1 if o.wind_speed_kt < 20 else 2
        sectors[round(o.wind_dir / 22.5) % 16][k] += 1
    if not total:
        return ""
    freq = [[100 * c / total for c in s] for s in sectors]
    fmax = charts.nice_max(max(sum(s) for s in freq) or 1)
    dom = max(range(16), key=lambda i: sum(sectors[i]))
    spec = {
        "freq": [[round(v, 3) for v in s] for s in freq],
        "fmax": float(fmax),
        "legend": [["#93cdf3", "10kt 미만"], ["#3b9be0", "10~20kt"], ["#6c5fd6", "20kt 이상"]],
        "titles": ["<10kt", "10~20kt", "20kt↑"],
        "calm": round(100 * calm / total, 1),
        "total": total,
        "dom": f"{NAMES[dom]}풍",
    }
    return charts.chart_html("rose", spec, "바람장미")


def temp_range(window, by_id):
    st = defaultdict(list)
    for o in window:
        if o.temperature_c is not None:
            st[o.station_id].append((o.obs_time, o.temperature_c))
    rows = sorted(((by_id[sid], min(v for _, v in vs), max(v for _, v in vs), max(vs)[1]) for sid, vs in st.items()),
                  key=lambda r: -r[0].lat)
    if not rows:
        return ""
    lo, hi = math.floor(min(r[1] for r in rows)) - 1, math.ceil(max(r[2] for r in rows)) + 1
    spec = {"rows": [[_short(s.name), mn, mxv, cur] for s, mn, mxv, cur in rows], "lo": lo, "hi": hi}
    return charts.chart_html("range", spec, "지점별 기온 범위")


# ── 시계열 ──
def temp_heatmap(buckets, hours, labels, by_id):
    stations = sorted({o.station_id for h in hours for o in buckets[h]}, key=lambda sid: -by_id[sid].lat)
    if not stations:
        return ""
    cells = []
    for r, sid in enumerate(stations):
        for c, h in enumerate(hours):
            vals = [o.temperature_c for o in buckets[h] if o.station_id == sid and o.temperature_c is not None]
            if vals:
                t = mean(vals)
                cells.append([r, c, temp_color(t), f"{by_id[sid].name} {labels[c]} {t:.1f}℃"])
    spec = {
        "rows": [_short(by_id[sid].name) for sid in stations],
        "cols": list(labels),
        "cells": cells,
        "bottom": [[temp_color(v), f"{v}°"] for v in range(-5, 26, 5)],
        "colEvery": 3, "rowLabelW": 70, "ch": 12,
    }
    return charts.chart_html("grid", spec, "기온 히트맵")


def flightcat_trend(buckets, hours, labels):
    rows = []
    for h in hours:
        latest = {}
        for o in buckets[h]:
            latest[o.station_id] = o
        cnt = Counter(flight_cat(o.visibility_m, o.ceiling_ft) for o in latest.values())
        cnt.pop(None, None)
        rows.append(cnt)
    if not any(rows):
        return ""
    bars = []
    for i, cnt in enumerate(rows):
        n = sum(cnt.values())
        bars.append([{"v": round(100 * cnt[k] / n, 2), "color": CAT_COLOR[k], "title": f"{labels[i]} {k} {cnt[k]}/{n}"}
                     for k in CAT_COLOR if n and cnt.get(k)])
    spec = {
        "labels": list(labels), "bars": bars, "yMax": 100,
        "yTicks": [[0, "0%"], [50, "50%"], [100, "100%"]],
        "legend": [[k, CAT_COLOR[k], "bar"] for k in CAT_COLOR],
        "labelEvery": 3, "lastLabel": True, "left": 34, "h": 210,
    }
    return charts.chart_html("stacked", spec, "비행범주 추이")


def _group_series(buckets, hours, by_id, groups, fn):
    out = []
    for code, label, color in groups:
        vals = []
        for h in hours:
            xs = [fn(o) for o in buckets[h] if by_id[o.station_id].branch == code]
            xs = [x for x in xs if x is not None]
            vals.append(round(mean(xs), 1) if xs else None)
        out.append((label, color, vals))
    return out


def spread_chart(buckets, hours, labels, by_id, groups):
    series = _group_series(buckets, hours, by_id, groups,
                           lambda o: o.temperature_c - o.dewpoint_c if None not in (o.temperature_c, o.dewpoint_c) else None)
    return charts.multi_line_chart(labels, series, band=(0, 2, "안개 위험 (습수 2℃ 이하)", "#e2574c"))


def qnh_chart(buckets, hours, labels, by_id, groups):
    series = _group_series(buckets, hours, by_id, groups, lambda o: o.qnh_inhg * 33.8639 if o.qnh_inhg else None)
    return charts.multi_line_chart(labels, series)


# ── 카탈로그 ──
KINDS = ("공간분포", "그래프", "시계열")


def catalog(d):
    """d: dashboard.build 가 계산한 원자료. → [{id, kind, title, tag, html, ai, more}]"""
    u = reverse
    items = [
        # 공간분포
        ("t_map", "공간분포", "기온 공간분포", "최신 관측 · ℃", map_temp(d["latest"], d["by_id"]),
         "지점별 현재 기온 분포의 특징을 설명해줘", u("core:home")),
        ("wind_map", "공간분포", "바람장", "풍향·풍속 · 화살표=불어가는 방향", map_wind(d["latest"], d["by_id"]),
         "현재 바람장 분포와 강풍 지역 알려줘", u("observations:amos")),
        ("fc_map", "공간분포", "비행범주 분포", "시정·운고 기준 VFR~LIFR", map_flightcat(d["latest"], d["by_id"]),
         "현재 VFR 미만인 지점과 원인 알려줘", u("observations:current_af")),
        ("rain_map", "공간분포", "강수량 분포", "24시간 누적", map_rain(d["window"], d["by_id"]),
         "최근 24시간 강수 분포와 많이 온 지역 알려줘", u("imagery:radar")),
        # 그래프
        ("rose", "그래프", "바람장미", "전 지점 · 24시간", wind_rose(d["window"]),
         "최근 24시간 주풍향과 풍속 분포 해석해줘", u("observations:amos")),
        ("t_range", "그래프", "지점별 기온 범위", "24시간 최저·최고·현재", temp_range(d["window"], d["by_id"]),
         "지점별 일교차가 큰 곳과 원인 알려줘", u("forecasts:nwp")),
        ("lowvis", "그래프", "시정 하위 기지", "단위: km", d["chart_lowvis"],
         "시정이 낮은 기지들의 원인과 회복 시점 알려줘", u("observations:current_af")),
        ("severe", "그래프", "악기상 기지", f"최신 관측 · {len(d['severe'])}개소",
         mark_safe(render_to_string("core/_severe.html", {"severe": d["severe"]})),
         "현재 악기상 기지들의 위험 요소와 작전 영향 알려줘", u("observations:current_af")),
        # 시계열
        ("temp_hum", "시계열", "기온·습도", "전 지점 평균 · 24시간",
         mark_safe(render_to_string("core/_daily_temp.html", {"daily": d["daily_temp"]}) + d["chart_temp"]),
         "최근 24시간 기온·습도 변화와 안개 가능성 분석해줘", u("forecasts:nwp")),
        ("rain_wind", "시계열", "강수·풍속", "전 지점 · 24시간", d["chart_wind"],
         "최근 24시간 강수와 풍속 변화 요약해줘", u("imagery:radar")),
        ("vis_wind", "시계열", "시정·풍속", "소속별 평균 · 24시간",
         mark_safe(f'<h4 class="ts-title">시정 <small>(km)</small></h4>{d["chart_vis_ts"]}'
                   f'<h4 class="ts-title">풍속 <small>(kt)</small></h4>{d["chart_wind_ts"]}'),
         "최근 24시간 시정과 풍속 변화를 소속별로 분석해줘", u("observations:current_af")),
        ("vis_trend", "시계열", "시정 저하 추이", "최근 6시간", d["chart_vis"],
         "최근 6시간 시정 저하 추세 분석해줘", u("forecasts:nwp")),
        ("t_heat", "시계열", "기온 히트맵", "지점×시간 · 24시간", temp_heatmap(d["buckets"], d["hours"], d["labels"], d["by_id"]),
         "지점별 시간대 기온 변화 패턴 분석해줘", u("forecasts:nwp")),
        ("fc_trend", "시계열", "비행범주 추이", "지점 비율 · 24시간", flightcat_trend(d["buckets"], d["hours"], d["labels"]),
         "최근 24시간 비행범주(VFR·IFR) 변화 추세 분석해줘", u("observations:current_af")),
        ("spread", "시계열", "습수·안개 위험", "기온-이슬점(℃) · 소속별",
         spread_chart(d["buckets"], d["hours"], d["labels"], d["by_id"], d["groups"]),
         "습수 추이로 본 안개 발생 가능성 알려줘", u("forecasts:nwp")),
        ("qnh", "시계열", "기압(QNH) 추이", "hPa · 소속별", qnh_chart(d["buckets"], d["hours"], d["labels"], d["by_id"], d["groups"]),
         "최근 24시간 기압 변화와 기압계 해석해줘", u("forecasts:nwp")),
    ]
    return [{"id": i, "kind": k, "title": t, "tag": g, "html": h or mark_safe('<p class="muted small">자료 없음</p>'),
             "ai": a, "more": m} for i, k, t, g, h, a, m in items]


# 카드 칸 → 기본 차트
SLOTS = [("s1", "vis_wind"), ("s2", "lowvis"), ("s3", "vis_trend"), ("s4", "temp_hum"), ("s5", "rain_wind"), ("s6", "severe")]
