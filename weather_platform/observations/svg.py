"""AMOS 풍향·풍속 다이얼 SVG (현행 기상정보지원기 AMOS 화면 승계)."""
import math

from django.utils.safestring import mark_safe


def _pt(c, r, deg):
    rad = math.radians(deg)
    return c + r * math.sin(rad), c - r * math.cos(rad)


def wind_dial(direction, speed, runways, size=240):
    c = size / 2
    r = c - 26
    parts = [f'<svg class="dial" viewBox="0 0 {size} {size}" role="img" aria-label="풍향 풍속">',
             f'<circle cx="{c}" cy="{c}" r="{r}" class="dial-ring"/>',
             f'<circle cx="{c}" cy="{c}" r="{r * 0.36}" class="dial-core"/>']
    for deg in range(0, 360, 10):
        x1, y1 = _pt(c, r, deg)
        x2, y2 = _pt(c, r - (9 if deg % 30 == 0 else 4), deg)
        parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="dial-tick"/>')
    labels = {0: "N", 90: "E", 180: "S", 270: "W"}
    for deg in range(0, 360, 30):
        x, y = _pt(c, r + 14, deg)
        parts.append(f'<text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle" class="dial-label">'
                     f'{labels.get(deg, f"{deg:03d}")}</text>')
    for axis in sorted({h % 180 for h in runways}):
        x1, y1 = _pt(c, r * 0.95, axis)
        x2, y2 = _pt(c, r * 0.95, axis + 180)
        parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="dial-runway"/>')
    if direction is not None and speed:
        sx, sy = _pt(c, r * 0.98, direction)
        ex, ey = _pt(c, r * 0.45, direction)
        # 화살촉: 바람이 불어오는 방향(direction) 쪽으로 날개를 편다
        left = _pt_from(ex, ey, direction + 25, 13)
        right = _pt_from(ex, ey, direction - 25, 13)
        parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" class="dial-arrow"/>')
        parts.append(f'<polygon points="{ex:.1f},{ey:.1f} {left[0]:.1f},{left[1]:.1f} {right[0]:.1f},{right[1]:.1f}" '
                     f'class="dial-head"/>')
    dir_txt = "VRB" if direction is None else f"{direction:03d} DEG"
    spd_txt = "CALM" if not speed else f"{speed:g} knot"
    parts.append(f'<text x="{c}" y="{c - 2}" text-anchor="middle" class="dial-value">{dir_txt}</text>')
    parts.append(f'<text x="{c}" y="{c + 16}" text-anchor="middle" class="dial-sub">{spd_txt}</text>')
    parts.append("</svg>")
    return mark_safe("".join(parts))


def _pt_from(x, y, deg, length):
    rad = math.radians(deg)
    return x + length * math.sin(rad), y - length * math.cos(rad)
