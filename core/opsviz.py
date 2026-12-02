"""관측 상황판 > 작전영향 판단: 판단자료 드롭다운에 들어가는 시각화 8종.

판정은 모두 규칙 엔진(operations.impact, 임무별 임계값)이 하고 LLM 은 관여하지 않는다.
현재 = 최신 관측, 향후 = 수치예보(KIM) 지점값. 기본 임무는 '훈련비행'.
차트는 데이터 스펙만 만들고 그리기는 static/js/rchart.js 가 칸 너비에 맞춰 한다(반응형).
"""
from collections import Counter, defaultdict
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe

from forecasts.models import forecast_series
from operations import impact
from operations.models import MissionProfile

from . import charts
from .viz import map_html, mark, pc, pt, side_spec, _short, _xy

G_COLOR = {impact.GO: "#2e9d5b", impact.LIMITED: "#e3a21a", impact.NOGO: "#d6453d", impact.UNKNOWN: "#9aa5b1"}
ORDER = (impact.GO, impact.LIMITED, impact.NOGO, impact.UNKNOWN)
HOURS = 24


def _grade_legend():
    """범례 항목은 [이름, 색, 종류] (rchart.js 의 legend 순서)."""
    return [[impact.LABEL[g], G_COLOR[g], "bar"] for g in ORDER]


class Ctx:
    """기지별 임계값·현재 판정·향후 24시간 판정을 한 번만 계산해 둔다."""

    def __init__(self, airbases, latest, ref):
        self.ref = ref
        self.missions = list(MissionProfile.objects.all())
        self.mission = next((m for m in self.missions if m.name == "훈련비행"), self.missions[0] if self.missions else None)
        self.bases = sorted(airbases, key=lambda s: -s.lat)
        self.latest = latest
        self._thr = {}
        self.now = {}       # base.id → Result (현재)
        self.future = {}    # base.id → [(valid_time, Result)]
        self.hours = [ref.replace(minute=0, second=0, microsecond=0) + timedelta(hours=h) for h in range(1, HOURS + 1)]
        if not self.mission:
            return
        for s in self.bases:
            ob = latest.get(s.id)
            if ob:
                self.now[s.id] = self.eval(self.mission, s, ob.as_values())
            pts = forecast_series(s, self.hours[0] - timedelta(minutes=30), self.hours[-1] + timedelta(minutes=30))
            self.future[s.id] = [(p.valid_time, self.eval(self.mission, s, p.as_values())) for p in pts]

    def thr(self, mission, s):
        key = (mission.pk, s.pk)
        if key not in self._thr:
            self._thr[key] = impact.thresholds_for(mission, s)
        return self._thr[key]

    def eval(self, mission, s, values):
        return impact.evaluate(values, self.thr(mission, s), s.runway_headings)

    def grade_at(self, s, hour):
        for t, r in self.future.get(s.id, []):
            if abs((t - hour).total_seconds()) < 1800:
                return r.grade
        return None


# 1. 공간분포: 기지별 현재 판정
def ops_map(c):
    if not c.now:
        return ""
    marks = []
    for s in c.bases:
        r = c.now.get(s.id)
        if not r:
            continue
        x, y = _xy(s)
        why = " · ".join(r.reasons) or "기준 이내"
        marks.append(mark(f"{s.name} {impact.LABEL[r.grade]} — {why}",
                          pc(x, y, 8.5, G_COLOR[r.grade], "vm-dot"),
                          pt(x, y + 3.5, impact.LABEL[r.grade][0], "vm-in", "middle")))
    cnt = Counter(r.grade for r in c.now.values())
    legend = [(G_COLOR[g], f"{impact.LABEL[g]} {cnt.get(g, 0)}개소") for g in ORDER]
    bad = sorted(((s, c.now[s.id]) for s in c.bases if s.id in c.now and c.now[s.id].grade in (impact.NOGO, impact.LIMITED)),
                 key=lambda r: -impact.RANK[r[1].grade])[:5]
    rows = [(_short(s.name), (r.items and next((i.label for i in r.items if i.grade == r.grade), "")) or impact.LABEL[r.grade])
            for s, r in bad]
    return map_html(marks, side_spec(legend, "제한·불가 기지 (요인)", rows or [("전 기지", "가능")]))


# 2. 기지×시간 작전가능 매트릭스
def ops_matrix(c):
    if not c.future:
        return ""
    cells = []
    for i, s in enumerate(c.bases):
        for j, hr in enumerate(c.hours):
            g = c.grade_at(s, hr) or impact.UNKNOWN
            cells.append([i, j, G_COLOR[g], f"{s.name} {timezone.localtime(hr):%d일 %H시} {impact.LABEL[g]}"])
    spec = {
        "rows": [_short(s.name) for s in c.bases],
        "cols": [f"{timezone.localtime(hr):%H}" for hr in c.hours],
        "cells": cells,
        "top": _grade_legend(),
        "dayLines": [j for j, hr in enumerate(c.hours) if timezone.localtime(hr).hour == 0],
        "colEvery": 3, "rowLabelW": 70, "ch": 16,
    }
    return charts.chart_html("grid", spec, "기지×시간 작전가능")


# 3. 임무별 작전가능 기지 수 (현재)
def ops_missions(c):
    rows = []
    for m in c.missions:
        cnt = Counter()
        for s in c.bases:
            ob = c.latest.get(s.id)
            cnt[c.eval(m, s, ob.as_values()).grade if ob else impact.UNKNOWN] += 1
        rows.append((m.name, cnt))
    if not rows:
        return ""
    top, rh = 34, 34
    spec_rows = [{"label": name,
                  "segs": [{"v": cnt[g], "color": G_COLOR[g], "title": f"{name} {impact.LABEL[g]} {cnt[g]}개소",
                            "text": str(cnt[g])} for g in ORDER if cnt.get(g)],
                  "end": ""} for name, cnt in rows]
    spec = {
        "rows": spec_rows, "scale": "fraction", "labelW": 70, "padR": 14, "top": top, "rh": rh,
        "bh": 20, "by": 3, "labelDy": 16, "labelCls": "vl strong", "endMode": "bar", "endDy": 0, "endCls": "",
        "legend": _grade_legend(), "segText": True, "h": top + rh * len(rows) + 6,
    }
    return charts.chart_html("hbars", spec, "임무별 작전가능 기지")


# 4. 제한 요인 분석 (향후 24시간, 기지·시간 합계)
def ops_factors(c):
    cnt = defaultdict(Counter)
    for rows in c.future.values():
        for _, r in rows:
            for it in r.items:
                if it.grade in (impact.LIMITED, impact.NOGO):
                    cnt[it.label][it.grade] += 1
    if not cnt:
        return mark_safe('<div class="planned-box ok"><span>향후 24시간 제한 요인 없음</span></div>')
    items = sorted(cnt.items(), key=lambda kv: -sum(kv[1].values()))
    top, rh = 34, 28
    top_v = charts.nice_max(max(sum(v.values()) for _, v in items))
    spec_rows = [{"label": label,
                  "segs": [{"v": v[g], "color": G_COLOR[g], "title": f"{label} {impact.LABEL[g]} {v[g]}건"}
                           for g in (impact.NOGO, impact.LIMITED) if v.get(g)],
                  "end": f"{sum(v.values())}건"} for label, v in items]
    spec = {
        "rows": spec_rows, "scale": "value", "vmax": float(top_v), "labelW": 64, "padR": 30,
        "top": top, "rh": rh, "bh": 17, "by": 3, "labelDy": 15, "labelCls": "vl strong",
        "endMode": "bar", "endDy": 15, "endCls": "vl",
        "legend": [["제한", "#e3a21a", "bar"], ["불가", "#d6453d", "bar"]],
        "foot": f"기지×시간 판정 중 해당 요인이 기준을 넘은 횟수 · 향후 {HOURS}시간",
        "h": top + rh * len(items) + 24,
    }
    return charts.chart_html("hbars", spec, "제한 요인 분석")


# 5. 기지별 측풍 vs 기준
def ops_crosswind(c):
    rows = []
    for s in c.bases:
        ob = c.latest.get(s.id)
        xw = impact.crosswind(ob.wind_dir, ob.wind_speed_kt, s.runway_headings) if ob else None
        t = next((t for t in c.thr(c.mission, s) if t.variable == "crosswind_kt"), None) if c.mission else None
        if xw is not None:
            rows.append((s, xw, t))
    if not rows:
        return ""
    vmax = charts.nice_max(max([xw for _, xw, _ in rows] + [t.nogo_value for _, _, t in rows if t]) * 1.05)
    spec_rows = []
    for s, xw, t in rows:
        g = impact.grade_value(xw, t) if t else impact.UNKNOWN
        color = "#3b9be0" if g == impact.GO else G_COLOR[g]
        spec_rows.append({"label": _short(s.name), "v": float(xw), "color": color,
                          "title": f"{s.name} 측풍 {xw:g}kt",
                          "lim": [t.limited_value, t.nogo_value] if t else None})
    spec = {
        "rows": spec_rows, "vmax": float(vmax),
        "ticks": list(range(0, int(vmax) + 1, max(5, int(vmax) // 5))),
        "left": 64, "top": 30, "rh": 14, "labelCls": "tk", "barH": 9, "limColors": [G_COLOR[impact.LIMITED], G_COLOR[impact.NOGO]],
        "legend": [["측풍", "#3b9be0", "bar"], ["제한 기준", G_COLOR[impact.LIMITED], "line"], ["불가 기준", G_COLOR[impact.NOGO], "line"]],
    }
    return charts.chart_html("xbars", spec, "기지별 측풍")


# 6. 기지별 작전가능 시간 비율 (향후 24시간)
def ops_ratio(c):
    rows = [(s, Counter(r.grade for _, r in c.future.get(s.id, []))) for s in c.bases]
    rows = [r for r in rows if sum(r[1].values())]
    if not rows:
        return ""
    rows.sort(key=lambda r: -r[1][impact.GO] / sum(r[1].values()))
    top, rh = 32, 14
    spec_rows = []
    for s, cnt in rows:
        n = sum(cnt.values())
        spec_rows.append({"label": _short(s.name),
                          "segs": [{"v": cnt[g], "color": G_COLOR[g], "title": f"{s.name} {impact.LABEL[g]} {cnt[g]}시간"}
                                   for g in ORDER if cnt.get(g)],
                          "end": f"{100 * cnt[impact.GO] / n:.0f}%"})
    spec = {
        "rows": spec_rows, "scale": "fraction", "labelW": 64, "padR": 40, "top": top, "rh": rh,
        "bh": 10, "by": 2, "labelDy": 10, "labelCls": "tk", "endMode": "edge", "endDy": 10, "endCls": "tk",
        "legend": _grade_legend(),
        "foot": f"오른쪽 % = 향후 {HOURS}시간 중 '가능' 비율",
        "h": top + rh * len(rows) + 16,
    }
    return charts.chart_html("hbars", spec, "기지별 작전가능 시간 비율")


# 7. 시정·운고 임계 분석 (산점도)
def ops_scatter(c):
    pts_in = []
    for s in c.bases:
        ob = c.latest.get(s.id)
        if ob and ob.visibility_m is not None:
            pts_in.append((s, ob.visibility_m / 1000, min(ob.ceiling_ft or 10000, 10000), c.now.get(s.id)))
    if not pts_in or not c.mission:
        return ""
    thr = {t.variable: t for t in c.thr(c.mission, pts_in[0][0])}
    xmax, ymax = 12.0, 10000.0
    bands, labels = [], []
    v, cg = thr.get("visibility_m"), thr.get("ceiling_ft")
    if v and cg:  # 판정 구역 음영: 불가(빨강) ⊂ 제한(노랑)
        lim_c, nogo_c = G_COLOR[impact.LIMITED], G_COLOR[impact.NOGO]
        bands = [
            {"x0": 0, "x1": xmax, "y0": 0, "y1": min(cg.limited_value, ymax), "color": lim_c, "op": .12},
            {"x0": 0, "x1": min(v.limited_value / 1000, xmax), "y0": 0, "y1": ymax, "color": lim_c, "op": .12},
            {"x0": 0, "x1": xmax, "y0": 0, "y1": min(cg.nogo_value, ymax), "color": nogo_c, "op": .14},
            {"x0": 0, "x1": min(v.nogo_value / 1000, xmax), "y0": 0, "y1": ymax, "color": nogo_c, "op": .14},
        ]
        labels = [{"x": min(v.nogo_value / 1000, xmax), "text": "불가", "color": nogo_c},
                  {"x": min(v.limited_value / 1000, xmax), "text": "제한", "color": lim_c}]
    # 같은 위치(시정·운고 동일)의 기지는 점 하나로 묶고 "청주 외 3" 처럼 표시
    spots = defaultdict(list)
    for s, km, ft, r in pts_in:
        spots[(round(km, 1), round(ft, -2))].append((s, r.grade if r else impact.UNKNOWN))
    points = []
    for (km, ft), group in spots.items():
        g = max((gr for _, gr in group), key=impact.RANK.get)
        names = ", ".join(_short(s.name) for s, _ in group)
        label = _short(group[0][0].name) + (f" 외 {len(group) - 1}" if len(group) > 1 else "")
        points.append({"x": min(km, xmax), "y": min(ft, ymax), "r": 5 + min(len(group) - 1, 4), "color": G_COLOR[g],
                       "label": label, "title": f"{names} · 시정 {km:g}km · 운고 {ft:,.0f}ft · {impact.LABEL[g]}"})
    spec = {
        "xmax": xmax, "ymax": ymax, "h": 250,
        "xTicks": [[km, f"{km}{'+' if km == 12 else ''}"] for km in (0, 3, 6, 9, 12)],
        "yTicks": [[ft, f"{ft // 1000 if ft else 0}{'k' if ft else ''}"] for ft in (0, 2500, 5000, 7500, 10000)],
        "xTitle": "시정(km) →", "yTitle": "운고(ft) →",
        "bands": bands, "bandLabels": labels, "points": points,
    }
    return charts.chart_html("scatter", spec, "시정·운고 임계 분석")


# 8. 작전영향 추이 (향후 24시간, 판정별 기지 수)
def ops_trend(c):
    if not c.future:
        return ""
    n = len(c.bases) or 1
    bars, labels = [], []
    for hr in c.hours:
        cnt = Counter((c.grade_at(s, hr) or impact.UNKNOWN) for s in c.bases)
        lt = timezone.localtime(hr)
        bars.append([{"v": cnt[g], "color": G_COLOR[g], "title": f"{lt:%d일 %H시} {impact.LABEL[g]} {cnt[g]}개소"}
                     for g in ORDER if cnt.get(g)])
        labels.append(f"{lt:%H}시")
    spec = {
        "labels": labels, "bars": bars, "yMax": float(n),
        "yTicks": [[k, str(k)] for k in (0, n // 2, n)],
        "legend": _grade_legend(), "labelEvery": 3, "lastLabel": False, "left": 30, "h": 210,
    }
    return charts.chart_html("stacked", spec, "작전영향 추이")


def catalog(airbases, latest, ref):
    c = Ctx(airbases, latest, ref)
    m = c.mission.name if c.mission else "-"
    u = reverse
    items = [
        ("ops_matrix", "시계열", "작전가능 시간표", f"기지×시간 · {m} · 향후 {HOURS}h", ops_matrix(c),
         f"향후 24시간 기지별 {m} 가능 시간대를 요약해줘"),
        ("ops_map", "공간분포", "기지별 작전영향 현황", f"현재 · {m}", ops_map(c),
         f"지금 {m} 제한·불가 기지와 원인 알려줘"),
        ("ops_trend", "시계열", "작전영향 추이", f"판정별 기지 수 · 향후 {HOURS}h", ops_trend(c),
         f"향후 24시간 {m} 가능 기지 수 변화 추세 알려줘"),
        ("ops_ratio", "그래프", "기지별 작전가능 시간 비율", f"{m} · 향후 {HOURS}h", ops_ratio(c),
         f"향후 24시간 {m} 가능 시간이 적은 기지와 원인 알려줘"),
        ("ops_missions", "그래프", "임무별 작전가능 기지", "현재 · 4개 임무", ops_missions(c),
         "지금 임무별로 가능한 기지 수와 제한 원인 비교해줘"),
        ("ops_factors", "그래프", "제한 요인 분석", f"{m} · 향후 {HOURS}h", ops_factors(c),
         f"향후 24시간 {m}을 제한하는 주요 기상 요인 분석해줘"),
        ("ops_xwind", "그래프", "기지별 측풍", f"현재 · {m} 기준선", ops_crosswind(c),
         "지금 측풍이 기준에 가까운 기지와 활주로 운용 영향 알려줘"),
        ("ops_scatter", "그래프", "시정·운고 임계 분석", f"현재 · {m} 판정 구역", ops_scatter(c),
         f"지금 시정·운고가 {m} 기준에 가까운 기지 알려줘"),
    ]
    more = u("operations:impact")
    return [{"id": i, "cat": "ops", "kind": k, "title": t, "tag": g, "ai": a, "more": more,
             "html": h or mark_safe('<p class="muted small">자료 없음</p>')} for i, k, t, g, h, a in items]
