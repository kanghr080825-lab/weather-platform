"""외부 라이브러리 없이 서버에서 SVG 차트를 만든다 (폐쇄망·CDN 미사용)."""
import math

from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe


def _nice(v):
    """축 최댓값을 1·2·2.5·5×10^k 로 올림."""
    if v <= 0:
        return 1
    k = 10 ** math.floor(math.log10(v))
    return next(m * k for m in (1, 2, 2.5, 5, 10) if m * k >= v)


def _range(vals, zero=True):
    vals = [v for v in vals if v is not None]
    if not vals:
        return 0, 1
    lo, hi = min(vals), max(vals)
    if zero and lo >= 0:
        return 0, _nice(hi * 1.15)
    pad = (hi - lo) * 0.25 or 1
    return math.floor(lo - pad), math.ceil(hi + pad)


def _fmt(v):
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.1f}".rstrip("0").rstrip(".")


def _legend(items, width):
    """items: [(이름, 색, 'bar'|'line')] — 상단 가운데 범례."""
    widths = [len(n) * 11 + 26 for n, _, _ in items]
    x = (width - sum(widths)) / 2
    out = []
    for (name, color, kind), w in zip(items, widths):
        mark = (f'<rect x="{x:.0f}" y="6" width="10" height="10" rx="5" fill="{color}"/>' if kind == "bar" else
                f'<line x1="{x - 3:.0f}" y1="11" x2="{x + 13:.0f}" y2="11" stroke="{color}" stroke-width="2"/>'
                f'<circle cx="{x + 5:.0f}" cy="11" r="3" fill="{color}"/>')
        out.append(f'{mark}<text x="{x + 18:.0f}" y="15" class="lg">{escape(name)}</text>')
        x += w
    return "".join(out)


def bar_line_chart(labels, bars, line=None, *, bar_name="", line_name="", width=420, height=210,
                   bar_color="#93cdf3", line_color="#6c5fd6", bar_values=True, marks=()):
    """막대(왼쪽 축) + 선(오른쪽 축) 혼합 차트. 값이 None 이면 그 칸은 비운다.
    marks: [(막대 번호, 표시 글자, 색)] — 막대 위에 강조 표시(예: 일 최고/최저)."""
    n = len(labels)
    if not n:
        return ""
    left, right, top, bottom = 40, 40 if line else 12, 34, 26
    pw, ph = width - left - right, height - top - bottom
    b0, b1 = _range(bars)
    slot = pw / n

    def by(v, lo=b0, hi=b1):
        return top + ph * (hi - v) / ((hi - lo) or 1)

    parts = [_legend([(bar_name, bar_color, "bar")] + ([(line_name, line_color, "line")] if line else []), width)]
    for i in range(3):
        v = b0 + (b1 - b0) * i / 2
        parts.append(f'<line x1="{left}" y1="{by(v):.1f}" x2="{width - right}" y2="{by(v):.1f}" class="gl"/>'
                     f'<text x="{left - 6}" y="{by(v) + 4:.1f}" text-anchor="end" class="tk">{_fmt(v)}</text>')
    step = max(1, math.ceil(n / 8))
    for i, (lab, v) in enumerate(zip(labels, bars)):
        cx = left + slot * (i + .5)
        if v is not None:
            bw = min(slot * .62, 46)
            parts.append(f'<rect x="{cx - bw / 2:.1f}" y="{by(v):.1f}" width="{bw:.1f}" height="{by(b0) - by(v):.1f}" '
                         f'fill="{bar_color}" rx="2"><title>{escape(lab)}: {_fmt(v)}</title></rect>')
            if bar_values and n <= 8:
                parts.append(f'<text x="{cx:.1f}" y="{by(v) - 4:.1f}" text-anchor="middle" class="vl">{_fmt(v)}</text>')
        if i % step == 0 or i == n - 1:
            parts.append(f'<text x="{cx:.1f}" y="{height - 8}" text-anchor="middle" class="tk">{escape(lab)}</text>')
    for i, text, color in marks:
        if 0 <= i < n and bars[i] is not None:
            cx, y = left + slot * (i + .5), by(bars[i])
            parts.append(f'<rect x="{cx - slot * .4:.1f}" y="{y:.1f}" width="{slot * .8:.1f}" height="{by(b0) - y:.1f}" '
                         f'fill="none" stroke="{color}" stroke-width="1.5" rx="2"/>'
                         f'<text x="{cx:.1f}" y="{y - 5:.1f}" text-anchor="middle" class="mk" fill="{color}">{escape(text)}</text>')
    if line:
        l0, l1 = _range(line, zero=False)
        for i in range(3):
            v = l0 + (l1 - l0) * i / 2
            parts.append(f'<text x="{width - right + 6}" y="{by(v, l0, l1) + 4:.1f}" class="tk">{_fmt(v)}</text>')
        pts = [(left + slot * (i + .5), by(v, l0, l1), v) for i, v in enumerate(line) if v is not None]
        if pts:
            parts.append(f'<polyline fill="none" stroke="{line_color}" stroke-width="2" '
                         f'points="{" ".join(f"{x:.1f},{y:.1f}" for x, y, _ in pts)}"/>')
            parts += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{line_color}"/>' for x, y, _ in pts]
            x, y, v = pts[-1]
            parts.append(f'<text x="{x:.1f}" y="{y - 8:.1f}" text-anchor="middle" class="vl strong">{_fmt(v)}</text>')
    return mark_safe(f'<svg class="dchart" viewBox="0 0 {width} {height}" role="img">{"".join(parts)}</svg>')


def multi_line_chart(labels, series, *, width=420, height=210, band=None, end_labels=True):
    """series: [(이름, 색, [값...])] — 끝점에 값 표시(end_labels=False 로 끔). band: (하한, 상한, 이름, 색) 음영 구간."""
    n = len(labels)
    vals = [v for _, _, vs in series for v in vs if v is not None]
    if n < 2 or not vals:
        return ""
    left, right, top, bottom = 40, 30, 34, 26
    pw, ph = width - left - right, height - top - bottom
    lo, hi = _range(vals + ([band[0], band[1]] if band else []), zero=False)

    def xy(i, v):
        return left + pw * i / (n - 1), top + ph * (hi - v) / ((hi - lo) or 1)

    parts = [_legend([(name, color, "line") for name, color, _ in series], width)]
    if band:  # (하한, 상한, 이름, 색) — 위험 구간 음영
        b0, b1, blabel, bcolor = band
        y0, y1 = xy(0, min(max(b1, lo), hi))[1], xy(0, max(min(b0, hi), lo))[1]
        parts.append(f'<rect x="{left}" y="{y0:.1f}" width="{pw}" height="{y1 - y0:.1f}" fill="{bcolor}" opacity=".16"/>'
                     f'<text x="{width - right - 4}" y="{y1 - 4:.1f}" text-anchor="end" class="mk" fill="{bcolor}">{escape(blabel)}</text>')
    for i in range(3):
        v = lo + (hi - lo) * i / 2
        y = xy(0, v)[1]
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" class="gl"/>'
                     f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end" class="tk">{_fmt(v)}</text>')
    step = max(1, math.ceil(n / 6))
    for i, lab in enumerate(labels):
        if i % step == 0 or i == n - 1:
            parts.append(f'<text x="{xy(i, lo)[0]:.1f}" y="{height - 8}" text-anchor="middle" class="tk">{escape(lab)}</text>')
    for name, color, vs in series:
        pts = [xy(i, v) + (v,) for i, v in enumerate(vs) if v is not None]
        if not pts:
            continue
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" '
                     f'points="{" ".join(f"{x:.1f},{y:.1f}" for x, y, _ in pts)}"/>')
        parts += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.5" fill="{color}"/>' for x, y, _ in pts]
        if end_labels:
            x, y, v = pts[-1]
            parts.append(f'<text x="{x:.1f}" y="{y - 7:.1f}" text-anchor="middle" class="vl strong">{_fmt(v)}</text>')
    return mark_safe(f'<svg class="dchart" viewBox="0 0 {width} {height}" role="img">{"".join(parts)}</svg>')


def line_chart(points, *, title="", unit="", width=640, height=170, color="#1f6fb2"):
    """points: [(aware datetime, value|None), ...]"""
    vals = [v for _, v in points if v is not None]
    if len(vals) < 2:
        return ""
    vmin, vmax = min(vals), max(vals)
    if vmax == vmin:
        vmin, vmax = vmin - 1, vmax + 1
    left, right, top, bottom = 46, 12, 24, 26
    n = len(points)

    def x(i):
        return left + (width - left - right) * i / max(n - 1, 1)

    def y(v):
        return top + (height - top - bottom) * (vmax - v) / (vmax - vmin)

    segs, cur = [], []
    for i, (_, v) in enumerate(points):
        if v is None:
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(f"{x(i):.1f},{y(v):.1f}")
    if cur:
        segs.append(cur)
    lines = "".join(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{" ".join(s)}"/>' for s in segs)
    t0 = timezone.localtime(points[0][0]).strftime("%d일 %H시")
    t1 = timezone.localtime(points[-1][0]).strftime("%d일 %H시")
    svg = f"""<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">
<text x="{left}" y="15" class="chart-title">{escape(title)} ({escape(unit)})</text>
<line x1="{left}" y1="{top}" x2="{left}" y2="{height - bottom}" class="axis"/>
<line x1="{left}" y1="{height - bottom}" x2="{width - right}" y2="{height - bottom}" class="axis"/>
<text x="{left - 4}" y="{top + 4}" text-anchor="end" class="tick">{vmax:g}</text>
<text x="{left - 4}" y="{height - bottom}" text-anchor="end" class="tick">{vmin:g}</text>
<text x="{left}" y="{height - 8}" class="tick">{t0}</text>
<text x="{width - right}" y="{height - 8}" text-anchor="end" class="tick">{t1}</text>
{lines}</svg>"""
    return mark_safe(svg)
