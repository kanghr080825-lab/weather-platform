"""관측 상황판 시각화 카탈로그 — 사용자가 카드마다 골라 보는 차트 16종.

자료: 플랫폼에 수집된 지상관측(기상청 ASOS · 공군 AMOS · 민간공항 METAR 형식, 시연은 합성 데이터).
외부 라이브러리 없이 서버에서 SVG 로 그린다(폐쇄망). 지도형 차트는 통계청 시도 경계를
<symbol id="kr-base"> 로 한 번만 넣고 <use> 로 재사용한다.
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
SIDE_W = 170

CAT_COLOR = {"VFR": "#2e9d5b", "MVFR": "#3b6fd8", "IFR": "#d6453d", "LIFR": "#b03fc0"}
CAT_DESC = {"VFR": "시정 8km↑·운고 3000ft↑", "MVFR": "시정 5~8km 또는 운고 1000~3000ft",
            "IFR": "시정 1.6~5km 또는 운고 500~1000ft", "LIFR": "시정 1.6km↓ 또는 운고 500ft↓"}


@lru_cache(maxsize=1)
def base_map_symbol():
    """통계청 시도 경계 → 재사용 심볼(약간 단순화)."""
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


def _side(legend, title, rows):
    """지도 오른쪽 범례·순위 목록."""
    x, y, out = MAP_W + 14, 18, []
    for color, label in legend:
        out.append(f'<rect x="{x}" y="{y - 9}" width="11" height="11" rx="3" fill="{color}"/>'
                   f'<text x="{x + 17}" y="{y}" class="vm-lg">{escape(label)}</text>')
        y += 17
    y += 10
    out.append(f'<text x="{x}" y="{y}" class="vm-st">{escape(title)}</text>')
    y += 6
    for name, val in rows:
        y += 18
        out.append(f'<line x1="{x}" y1="{y + 6}" x2="{MAP_W + SIDE_W - 4}" y2="{y + 6}" class="gl"/>'
                   f'<text x="{x}" y="{y}" class="vm-row">{escape(name)}</text>'
                   f'<text x="{MAP_W + SIDE_W - 6}" y="{y}" text-anchor="end" class="vm-val">{escape(val)}</text>')
    return "".join(out)


def _map(marks, side):
    return mark_safe(f'<svg class="dchart vmap" viewBox="0 0 {MAP_W + SIDE_W} {MAP_H}" role="img">'
                     f'<rect class="vm-sea" width="{MAP_W}" height="{MAP_H}" rx="6"/>'
                     f'<use href="#kr-base" width="{MAP_W}" height="{MAP_H}"/>{marks}{side}</svg>')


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
    marks = "".join(f'<g transform="translate({_xy(s)[0]:.1f},{_xy(s)[1]:.1f})"><title>{escape(s.name)} {t:g}℃</title>'
                    f'<circle r="10" fill="{temp_color(t)}" class="vm-dot"/>'
                    f'<text y="3.5" text-anchor="middle" class="vm-in">{t:.0f}</text></g>' for s, t in rows)
    legend = [(temp_color(v), f"{v}℃") for v in (0, 5, 10, 15, 20)]
    side = _side(legend, "최고 · 최저", [(_short(s.name), f"{t:g}℃") for s, t in rows[:3]]
                 + [(_short(s.name), f"{t:g}℃") for s, t in rows[-3:]])
    return _map(marks, side)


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
        marks.append(f'<g><title>{escape(s.name)} {o.wind_dir or 0:03d}° {kt:g}kt{f" G{gust:g}" if gust else ""}</title>'
                     f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{tx:.1f}" y2="{ty:.1f}" stroke="{c}" stroke-width="2.6" stroke-linecap="round"/>'
                     f'<polygon points="{tx:.1f},{ty:.1f} {hx1:.1f},{hy1:.1f} {hx2:.1f},{hy2:.1f}" fill="{c}"/>'
                     f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" class="vm-base"/></g>')
    legend = [("#2fa3d6", "10kt 미만"), ("#2fb67a", "10~15kt"), ("#f0a92e", "15~25kt"), ("#e2574c", "25~35kt"), ("#a43fc0", "35kt 이상")]
    top = sorted(rows, key=lambda r: -max(r[1].wind_speed_kt, r[1].gust_kt or 0))[:5]
    side = _side(legend, "최대 풍속(돌풍)", [(_short(s.name), f"{o.wind_speed_kt:g}" + (f"G{o.gust_kt:g}" if o.gust_kt else "") + "kt")
                                          for s, o in top])
    return _map("".join(marks), side)


def map_flightcat(latest, by_id):
    rows = [(by_id[sid], flight_cat(o.visibility_m, o.ceiling_ft), o) for sid, o in latest.items()]
    rows = [r for r in rows if r[1]]
    if not rows:
        return ""
    marks = "".join(f'<g transform="translate({_xy(s)[0]:.1f},{_xy(s)[1]:.1f})"><title>{escape(s.name)} {c} · 시정 '
                    f'{o.visibility_m or 0:,.0f}m · 운고 {o.ceiling_ft or "-"}ft</title>'
                    f'<circle r="7.5" fill="{CAT_COLOR[c]}" class="vm-dot"/></g>' for s, c, o in rows)
    cnt = Counter(c for _, c, _ in rows)
    legend = [(CAT_COLOR[k], f"{k} {cnt.get(k, 0)}개소") for k in CAT_COLOR]
    bad = sorted((r for r in rows if r[1] != "VFR"), key=lambda r: list(CAT_COLOR).index(r[1]), reverse=True)[:5]
    side = _side(legend, "VFR 미만 지점", [(_short(s.name), c) for s, c, _ in bad] or [("전 지점", "VFR")])
    return _map(marks, side)


def map_rain(window, by_id):
    tot = defaultdict(float)
    for o in window:
        tot[o.station_id] += o.precip_mm or 0
    if not tot:
        return ""
    marks = []
    for sid, mm in tot.items():
        x, y = _xy(by_id[sid])
        if mm <= 0:
            marks.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.5" class="vm-base"><title>{escape(by_id[sid].name)} 0mm</title></circle>')
            continue
        r = min(5 + math.sqrt(mm) * 3, 24)
        marks.append(f'<g><title>{escape(by_id[sid].name)} {mm:.1f}mm</title>'
                     f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="#2f86e0" fill-opacity=".45" stroke="#2f86e0"/>'
                     f'<text x="{x:.1f}" y="{y + 3.5:.1f}" text-anchor="middle" class="vm-in dark">{mm:.0f}</text></g>')
    top = sorted(((by_id[sid], mm) for sid, mm in tot.items() if mm > 0), key=lambda r: -r[1])[:5]
    legend = [("#2f86e0", "원 크기 = 24시간 누적(mm)")]
    side = _side(legend, "누적 강수 상위", [(_short(s.name), f"{mm:.1f}mm") for s, mm in top] or [("강수 없음", "-")])
    return _map("".join(marks), side)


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
    fmax = charts._nice(max(sum(s) for s in freq) or 1)
    cx, cy, R = 120, 118, 98
    colors = ["#93cdf3", "#3b9be0", "#6c5fd6"]
    out = []
    for i in range(1, 5):
        r = R * i / 4
        out.append(f'<circle cx="{cx}" cy="{cy}" r="{r:.1f}" class="gl" fill="none"/>'
                   f'<text x="{cx + 3}" y="{cy - r + 10:.1f}" class="tk">{fmax * i / 4:g}%</text>')
    for lab, ang in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
        a = math.radians(ang)
        out.append(f'<text x="{cx + math.sin(a) * (R + 10):.1f}" y="{cy - math.cos(a) * (R + 10) + 4:.1f}" '
                   f'text-anchor="middle" class="vl strong">{lab}</text>')

    def wedge(a_deg, r0, r1, w=9):
        a0, a1 = math.radians(a_deg - w), math.radians(a_deg + w)
        p = lambda a, r: f"{cx + math.sin(a) * r:.1f},{cy - math.cos(a) * r:.1f}"  # noqa: E731
        return (f"M{p(a0, r0)} L{p(a0, r1)} A{r1:.1f},{r1:.1f} 0 0 1 {p(a1, r1)} "
                f"L{p(a1, r0)} A{r0:.1f},{r0:.1f} 0 0 0 {p(a0, r0)}Z")

    for i, s in enumerate(freq):
        r0 = 0
        for k, f in enumerate(s):
            if f <= 0:
                continue
            r1 = r0 + R * f / fmax
            out.append(f'<path d="{wedge(i * 22.5, max(r0, .5), r1)}" fill="{colors[k]}" stroke="var(--panel)" stroke-width=".6">'
                       f'<title>{i * 22.5:g}° {["<10kt", "10~20kt", "20kt↑"][k]} {f:.1f}%</title></path>')
            r0 = r1
    x = 250
    for k, lab in enumerate(["10kt 미만", "10~20kt", "20kt 이상"]):
        out.append(f'<rect x="{x}" y="{40 + k * 20}" width="12" height="12" rx="3" fill="{colors[k]}"/>'
                   f'<text x="{x + 18}" y="{50 + k * 20}" class="lg">{lab}</text>')
    dom = max(range(16), key=lambda i: sum(sectors[i]))
    names = "북 북북동 북동 동북동 동 동남동 남동 남남동 남 남남서 남서 서남서 서 서북서 북서 북북서".split()
    out.append(f'<text x="{x}" y="128" class="lg">주풍향</text><text x="{x}" y="148" class="vl strong big">{names[dom]}풍</text>'
               f'<text x="{x}" y="174" class="lg">무풍(1kt 미만)</text><text x="{x}" y="192" class="vl strong">{100 * calm / total:.1f}%</text>'
               f'<text x="{x}" y="214" class="tk">관측 {total}건 · 24시간</text>')
    return mark_safe(f'<svg class="dchart" viewBox="0 0 400 236" role="img">{"".join(out)}</svg>')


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
    left, right, top, rh = 74, 14, 24, 14
    width, height = 420, top + rh * len(rows) + 22
    X = lambda v: left + (width - left - right) * (v - lo) / (hi - lo)  # noqa: E731
    out = [f'<text x="{left}" y="13" class="lg">● 최저 ● 최고 │ 현재 (24시간, 북→남)</text>']
    for t in range(lo, hi + 1, max(1, (hi - lo) // 5)):
        out.append(f'<line x1="{X(t):.1f}" y1="{top - 4}" x2="{X(t):.1f}" y2="{height - 20}" class="gl"/>'
                   f'<text x="{X(t):.1f}" y="{height - 6}" text-anchor="middle" class="tk">{t}°</text>')
    for i, (s, mn, mxv, cur) in enumerate(rows):
        y = top + rh * i + 6
        out.append(f'<text x="{left - 6}" y="{y + 4}" text-anchor="end" class="tk">{escape(_short(s.name))}</text>'
                   f'<line x1="{X(mn):.1f}" y1="{y}" x2="{X(mxv):.1f}" y2="{y}" stroke="var(--flow-line)" stroke-width="4" stroke-linecap="round"/>'
                   f'<circle cx="{X(mn):.1f}" cy="{y}" r="4" fill="#3b6fd8"><title>최저 {mn:g}℃</title></circle>'
                   f'<circle cx="{X(mxv):.1f}" cy="{y}" r="4" fill="#e2574c"><title>최고 {mxv:g}℃</title></circle>'
                   f'<line x1="{X(cur):.1f}" y1="{y - 5}" x2="{X(cur):.1f}" y2="{y + 5}" stroke="var(--ink)" stroke-width="2"><title>현재 {cur:g}℃</title></line>')
    return mark_safe(f'<svg class="dchart" viewBox="0 0 {width} {height}" role="img">{"".join(out)}</svg>')


# ── 시계열 ──
def temp_heatmap(buckets, hours, labels, by_id):
    stations = sorted({o.station_id for h in hours for o in buckets[h]}, key=lambda sid: -by_id[sid].lat)
    if not stations:
        return ""
    left, top, ch = 70, 8, 12
    cw = (420 - left - 6) / len(hours)
    height = top + ch * len(stations) + 40
    out = []
    for r, sid in enumerate(stations):
        y = top + ch * r
        out.append(f'<text x="{left - 5}" y="{y + 9}" text-anchor="end" class="tk">{escape(_short(by_id[sid].name))}</text>')
        for c, h in enumerate(hours):
            vals = [o.temperature_c for o in buckets[h] if o.station_id == sid and o.temperature_c is not None]
            if vals:
                t = mean(vals)
                out.append(f'<rect x="{left + c * cw:.1f}" y="{y}" width="{cw - .6:.1f}" height="{ch - .6}" fill="{temp_color(t)}">'
                           f'<title>{escape(by_id[sid].name)} {labels[c]} {t:.1f}℃</title></rect>')
    yb = top + ch * len(stations)
    for c in range(0, len(hours), 3):
        out.append(f'<text x="{left + c * cw + cw / 2:.1f}" y="{yb + 12}" text-anchor="middle" class="tk">{labels[c]}</text>')
    for i, v in enumerate(range(-5, 26, 5)):
        x = left + i * 50
        out.append(f'<rect x="{x}" y="{yb + 20}" width="50" height="8" fill="{temp_color(v)}"/>'
                   f'<text x="{x}" y="{yb + 38}" class="tk">{v}°</text>')
    return mark_safe(f'<svg class="dchart" viewBox="0 0 420 {height}" role="img">{"".join(out)}</svg>')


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
    width, height, left, right, top, bottom = 420, 210, 34, 10, 34, 26
    pw, ph = width - left - right, height - top - bottom
    slot = pw / len(hours)
    out = [charts._legend([(k, CAT_COLOR[k], "bar") for k in CAT_COLOR], width)]
    for p in (0, 50, 100):
        y = top + ph * (1 - p / 100)
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" class="gl"/>'
                   f'<text x="{left - 5}" y="{y + 4:.1f}" text-anchor="end" class="tk">{p}%</text>')
    for i, cnt in enumerate(rows):
        n = sum(cnt.values())
        y = top + ph
        for k in CAT_COLOR:
            if not n or not cnt.get(k):
                continue
            hgt = ph * cnt[k] / n
            y -= hgt
            out.append(f'<rect x="{left + slot * i + 1:.1f}" y="{y:.1f}" width="{slot - 2:.1f}" height="{hgt:.1f}" fill="{CAT_COLOR[k]}">'
                       f'<title>{labels[i]} {k} {cnt[k]}/{n}</title></rect>')
        if i % 3 == 0 or i == len(rows) - 1:
            out.append(f'<text x="{left + slot * (i + .5):.1f}" y="{height - 8}" text-anchor="middle" class="tk">{labels[i]}</text>')
    return mark_safe(f'<svg class="dchart" viewBox="0 0 {width} {height}" role="img">{"".join(out)}</svg>')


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
