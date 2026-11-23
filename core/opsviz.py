"""관측 상황판 > 작전영향 판단: 판단자료 드롭다운에 들어가는 시각화 8종.

판정은 모두 규칙 엔진(operations.impact, 임무별 임계값)이 하고 LLM 은 관여하지 않는다.
현재 = 최신 관측, 향후 = 수치예보(KIM) 지점값. 기본 임무는 '훈련비행'.
"""
from collections import Counter, defaultdict
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe

from forecasts.models import forecast_series
from operations import impact
from operations.models import MissionProfile

from . import charts
from .viz import _map, _short, _side, _xy

G_COLOR = {impact.GO: "#2e9d5b", impact.LIMITED: "#e3a21a", impact.NOGO: "#d6453d", impact.UNKNOWN: "#9aa5b1"}
ORDER = (impact.GO, impact.LIMITED, impact.NOGO, impact.UNKNOWN)
HOURS = 24


def _svg(w, h, body):
    return mark_safe(f'<svg class="dchart" viewBox="0 0 {w} {h}" role="img">{body}</svg>')


def _legend_grades(width):
    return charts._legend([(impact.LABEL[g], G_COLOR[g], "bar") for g in ORDER], width)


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
        marks.append(f'<g transform="translate({x:.1f},{y:.1f})"><title>{escape(s.name)} {impact.LABEL[r.grade]} — {escape(why)}</title>'
                     f'<circle r="8.5" fill="{G_COLOR[r.grade]}" class="vm-dot"/>'
                     f'<text y="3.5" text-anchor="middle" class="vm-in">{impact.LABEL[r.grade][0]}</text></g>')
    cnt = Counter(r.grade for r in c.now.values())
    legend = [(G_COLOR[g], f"{impact.LABEL[g]} {cnt.get(g, 0)}개소") for g in ORDER]
    bad = sorted(((s, c.now[s.id]) for s in c.bases if s.id in c.now and c.now[s.id].grade in (impact.NOGO, impact.LIMITED)),
                 key=lambda r: -impact.RANK[r[1].grade])[:5]
    rows = [(_short(s.name), (r.items and next((i.label for i in r.items if i.grade == r.grade), "")) or impact.LABEL[r.grade])
            for s, r in bad]
    return _map("".join(marks), _side(legend, "제한·불가 기지 (요인)", rows or [("전 기지", "가")]))


# 2. 기지×시간 작전가능 매트릭스
def ops_matrix(c):
    if not c.future:
        return ""
    left, top, ch = 64, 30, 13
    cw = (420 - left - 6) / HOURS
    h = top + ch * len(c.bases) + 22
    out = [_legend_grades(420)]
    for i, s in enumerate(c.bases):
        y = top + ch * i
        out.append(f'<text x="{left - 5}" y="{y + 10}" text-anchor="end" class="tk">{escape(_short(s.name))}</text>')
        for j, hr in enumerate(c.hours):
            g = c.grade_at(s, hr) or impact.UNKNOWN
            out.append(f'<rect x="{left + j * cw:.1f}" y="{y}" width="{cw - .8:.1f}" height="{ch - .8}" rx="1.5" fill="{G_COLOR[g]}">'
                       f'<title>{escape(s.name)} {timezone.localtime(hr):%d일 %H시} {impact.LABEL[g]}</title></rect>')
    yb = top + ch * len(c.bases) + 14
    for j, hr in enumerate(c.hours):
        lt = timezone.localtime(hr)
        if j % 3 == 0:
            out.append(f'<text x="{left + j * cw + cw / 2:.1f}" y="{yb}" text-anchor="middle" class="tk">{lt:%H}</text>')
        if lt.hour == 0:
            out.append(f'<line x1="{left + j * cw:.1f}" y1="{top - 2}" x2="{left + j * cw:.1f}" y2="{yb - 10}" stroke="var(--ink)" stroke-dasharray="2 2"/>')
    return _svg(420, h, "".join(out))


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
    left, top, rh, width = 70, 34, 34, 420
    n = len(c.bases) or 1
    pw = width - left - 14
    out = [_legend_grades(width)]
    for i, (name, cnt) in enumerate(rows):
        y, x = top + rh * i, left
        out.append(f'<text x="{left - 6}" y="{y + 16}" text-anchor="end" class="vl strong">{escape(name)}</text>')
        for g in ORDER:
            if not cnt.get(g):
                continue
            w = pw * cnt[g] / n
            out.append(f'<rect x="{x:.1f}" y="{y + 3}" width="{w:.1f}" height="20" fill="{G_COLOR[g]}"><title>{name} {impact.LABEL[g]} {cnt[g]}개소</title></rect>'
                       + (f'<text x="{x + w / 2:.1f}" y="{y + 17}" text-anchor="middle" class="vm-in">{cnt[g]}</text>' if w > 14 else ""))
            x += w
    h = top + rh * len(rows) + 6
    return _svg(width, h, "".join(out))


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
    width, left, top, rh = 420, 64, 34, 28
    top_v = charts._nice(max(sum(v.values()) for _, v in items))
    pw = width - left - 30
    out = [charts._legend([("제한", G_COLOR[impact.LIMITED], "bar"), ("불가", G_COLOR[impact.NOGO], "bar")], width)]
    for i, (label, v) in enumerate(items):
        y, x = top + rh * i, left
        out.append(f'<text x="{left - 6}" y="{y + 15}" text-anchor="end" class="vl strong">{escape(label)}</text>')
        for g in (impact.NOGO, impact.LIMITED):
            if v.get(g):
                w = pw * v[g] / top_v
                out.append(f'<rect x="{x:.1f}" y="{y + 3}" width="{w:.1f}" height="17" fill="{G_COLOR[g]}" rx="2"><title>{label} {impact.LABEL[g]} {v[g]}건</title></rect>')
                x += w
        out.append(f'<text x="{x + 5:.1f}" y="{y + 15}" class="vl">{sum(v.values())}건</text>')
    h = top + rh * len(items) + 24
    out.append(f'<text x="{left}" y="{h - 6}" class="tk">기지×시간 판정 중 해당 요인이 기준을 넘은 횟수 · 향후 {HOURS}시간</text>')
    return _svg(width, h, "".join(out))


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
    width, left, top, rh = 420, 64, 30, 14
    vmax = charts._nice(max([xw for _, xw, _ in rows] + [t.nogo_value for _, _, t in rows if t]) * 1.05)
    X = lambda v: left + (width - left - 16) * v / vmax  # noqa: E731
    out = [charts._legend([("측풍", "#3b9be0", "bar"), ("제한 기준", G_COLOR[impact.LIMITED], "line"), ("불가 기준", G_COLOR[impact.NOGO], "line")], width)]
    for i, (s, xw, t) in enumerate(rows):
        y = top + rh * i
        g = impact.grade_value(xw, t) if t else impact.UNKNOWN
        color = "#3b9be0" if g == impact.GO else G_COLOR[g]
        out.append(f'<text x="{left - 5}" y="{y + 10}" text-anchor="end" class="tk">{escape(_short(s.name))}</text>'
                   f'<rect x="{left}" y="{y + 2}" width="{X(xw) - left:.1f}" height="9" rx="2" fill="{color}"><title>{s.name} 측풍 {xw:g}kt</title></rect>'
                   f'<text x="{X(xw) + 3:.1f}" y="{y + 10}" class="tk">{xw:g}</text>')
        if t:
            out.append(f'<line x1="{X(t.limited_value):.1f}" y1="{y}" x2="{X(t.limited_value):.1f}" y2="{y + 13}" stroke="{G_COLOR[impact.LIMITED]}" stroke-width="2"/>'
                       f'<line x1="{X(t.nogo_value):.1f}" y1="{y}" x2="{X(t.nogo_value):.1f}" y2="{y + 13}" stroke="{G_COLOR[impact.NOGO]}" stroke-width="2"/>')
    yb = top + rh * len(rows) + 14
    for v in range(0, int(vmax) + 1, max(5, int(vmax) // 5)):
        out.append(f'<text x="{X(v):.1f}" y="{yb}" text-anchor="middle" class="tk">{v}kt</text>')
    return _svg(width, yb + 6, "".join(out))


# 6. 기지별 작전가능 시간 비율 (향후 24시간)
def ops_ratio(c):
    rows = [(s, Counter(r.grade for _, r in c.future.get(s.id, []))) for s in c.bases]
    rows = [r for r in rows if sum(r[1].values())]
    if not rows:
        return ""
    rows.sort(key=lambda r: -r[1][impact.GO] / sum(r[1].values()))
    width, left, top, rh = 420, 64, 32, 14
    pw = width - left - 40
    out = [_legend_grades(width)]
    for i, (s, cnt) in enumerate(rows):
        y, x, n = top + rh * i, left, sum(cnt.values())
        out.append(f'<text x="{left - 5}" y="{y + 10}" text-anchor="end" class="tk">{escape(_short(s.name))}</text>')
        for g in ORDER:
            if cnt.get(g):
                w = pw * cnt[g] / n
                out.append(f'<rect x="{x:.1f}" y="{y + 2}" width="{w:.1f}" height="10" fill="{G_COLOR[g]}"><title>{s.name} {impact.LABEL[g]} {cnt[g]}시간</title></rect>')
                x += w
        out.append(f'<text x="{left + pw + 5}" y="{y + 10}" class="tk">{100 * cnt[impact.GO] / n:.0f}%</text>')
    h = top + rh * len(rows) + 16
    out.append(f'<text x="{left}" y="{h - 3}" class="tk">오른쪽 % = 향후 {HOURS}시간 중 \'가\' 비율</text>')
    return _svg(width, h, "".join(out))


# 7. 시정·운고 임계 분석 (산점도)
def ops_scatter(c):
    pts = []
    for s in c.bases:
        ob = c.latest.get(s.id)
        if ob and ob.visibility_m is not None:
            pts.append((s, ob.visibility_m / 1000, min(ob.ceiling_ft or 10000, 10000), c.now.get(s.id)))
    if not pts or not c.mission:
        return ""
    thr = {t.variable: t for t in c.thr(c.mission, pts[0][0])}
    width, height, left, right, top, bottom = 420, 250, 44, 12, 14, 32
    pw, ph = width - left - right, height - top - bottom
    X = lambda km: left + pw * min(km, 12) / 12  # noqa: E731
    Y = lambda ft: top + ph * (1 - min(ft, 10000) / 10000)  # noqa: E731
    out = []
    v, cg = thr.get("visibility_m"), thr.get("ceiling_ft")
    if v and cg:  # 판정 구역 음영: 불가(빨강) ⊂ 제한(노랑)
        out.append(f'<rect x="{left}" y="{Y(cg.limited_value):.1f}" width="{pw}" height="{Y(0) - Y(cg.limited_value):.1f}" fill="{G_COLOR[impact.LIMITED]}" opacity=".12"/>'
                   f'<rect x="{left}" y="{top}" width="{X(v.limited_value / 1000) - left:.1f}" height="{ph}" fill="{G_COLOR[impact.LIMITED]}" opacity=".12"/>'
                   f'<rect x="{left}" y="{Y(cg.nogo_value):.1f}" width="{pw}" height="{Y(0) - Y(cg.nogo_value):.1f}" fill="{G_COLOR[impact.NOGO]}" opacity=".14"/>'
                   f'<rect x="{left}" y="{top}" width="{X(v.nogo_value / 1000) - left:.1f}" height="{ph}" fill="{G_COLOR[impact.NOGO]}" opacity=".14"/>'
                   f'<text x="{X(v.nogo_value / 1000) - 3:.1f}" y="{top + 12}" text-anchor="end" class="mk" fill="{G_COLOR[impact.NOGO]}">불가</text>'
                   f'<text x="{X(v.limited_value / 1000) - 3:.1f}" y="{top + 12}" text-anchor="end" class="mk" fill="{G_COLOR[impact.LIMITED]}">제한</text>')
    for km in (0, 3, 6, 9, 12):
        out.append(f'<line x1="{X(km):.1f}" y1="{top}" x2="{X(km):.1f}" y2="{top + ph}" class="gl"/>'
                   f'<text x="{X(km):.1f}" y="{height - 16}" text-anchor="middle" class="tk">{km}{"+" if km == 12 else ""}</text>')
    for ft in (0, 2500, 5000, 7500, 10000):
        out.append(f'<line x1="{left}" y1="{Y(ft):.1f}" x2="{left + pw}" y2="{Y(ft):.1f}" class="gl"/>'
                   f'<text x="{left - 5}" y="{Y(ft) + 4:.1f}" text-anchor="end" class="tk">{ft // 1000 if ft else 0}{"k" if ft else ""}</text>')
    out.append(f'<text x="{left + pw / 2}" y="{height - 3}" text-anchor="middle" class="lg">시정(km) →</text>'
               f'<text x="10" y="{top + ph / 2}" transform="rotate(-90 10 {top + ph / 2})" text-anchor="middle" class="lg">운고(ft) →</text>')
    # 같은 위치(시정·운고 동일)의 기지는 점 하나로 묶고 "청주 외 3" 처럼 표시
    spots = defaultdict(list)
    for s, km, ft, r in pts:
        spots[(round(km, 1), round(ft, -2))].append((s, r.grade if r else impact.UNKNOWN))
    for (km, ft), group in spots.items():
        g = max((gr for _, gr in group), key=impact.RANK.get)
        names = ", ".join(_short(s.name) for s, _ in group)
        label = _short(group[0][0].name) + (f" 외 {len(group) - 1}" if len(group) > 1 else "")
        out.append(f'<g><title>{escape(names)} · 시정 {km:g}km · 운고 {ft:,.0f}ft · {impact.LABEL[g]}</title>'
                   f'<circle cx="{X(km):.1f}" cy="{Y(ft):.1f}" r="{5 + min(len(group) - 1, 4)}" fill="{G_COLOR[g]}" class="vm-dot"/>'
                   f'<text x="{X(km) - 9:.1f}" y="{Y(ft) + 3:.1f}" text-anchor="end" class="tk">{escape(label)}</text></g>')
    return _svg(width, height, "".join(out))


# 8. 작전영향 추이 (향후 24시간, 판정별 기지 수)
def ops_trend(c):
    if not c.future:
        return ""
    width, height, left, right, top, bottom = 420, 210, 30, 10, 34, 26
    pw, ph = width - left - right, height - top - bottom
    slot = pw / HOURS
    n = len(c.bases) or 1
    out = [_legend_grades(width)]
    for k in (0, n // 2, n):
        y = top + ph * (1 - k / n)
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" class="gl"/>'
                   f'<text x="{left - 5}" y="{y + 4:.1f}" text-anchor="end" class="tk">{k}</text>')
    for j, hr in enumerate(c.hours):
        cnt = Counter((c.grade_at(s, hr) or impact.UNKNOWN) for s in c.bases)
        y = top + ph
        for g in ORDER:
            if cnt.get(g):
                hgt = ph * cnt[g] / n
                y -= hgt
                out.append(f'<rect x="{left + slot * j + 1:.1f}" y="{y:.1f}" width="{slot - 2:.1f}" height="{hgt:.1f}" fill="{G_COLOR[g]}">'
                           f'<title>{timezone.localtime(hr):%d일 %H시} {impact.LABEL[g]} {cnt[g]}개소</title></rect>')
        if j % 3 == 0:
            out.append(f'<text x="{left + slot * (j + .5):.1f}" y="{height - 8}" text-anchor="middle" class="tk">{timezone.localtime(hr):%H}시</text>')
    return _svg(width, height, "".join(out))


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
