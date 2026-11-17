"""외부 라이브러리 없이 서버에서 SVG 차트를 만든다 (폐쇄망·CDN 미사용)."""
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe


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
