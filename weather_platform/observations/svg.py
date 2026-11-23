"""AMOS 풍향·풍속 다이얼 SVG (현행 기상정보지원기 AMOS 화면 승계)."""
import math

from django.utils.html import escape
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


# AMOS 실황 화면의 풍향 다이얼 (기상정보지원기 화면 승계). 눈금은 도를 10으로 나눈 값으로 적는다.
# 270도(27)가 위, 360도(36)가 오른쪽, 시계 방향으로 커진다. 좌표 기준은 200 x 200 viewBox.
AM_C, AM_RING_R, AM_TICK_R, AM_LABEL_R = 100, 66, (74, 77), 84


def _am_pt(deg, radius):
    rad = math.radians((deg - 270) % 360)
    return AM_C + radius * math.sin(rad), AM_C - radius * math.cos(rad)


def _am_arc(start, end, radius):
    x1, y1 = _am_pt(start, radius)
    x2, y2 = _am_pt(end, radius)
    large = 1 if (end - start) % 360 > 180 else 0
    return f"M{x1:.2f} {y1:.2f} A{radius} {radius} 0 {large} 1 {x2:.2f} {y2:.2f}"


def amos_dial(direction, dir_range, headings, center_label):
    """AMOS 풍향 다이얼 SVG. direction은 풍향(도), dir_range는 (최소, 최대), headings는 활주로 방위각 목록."""
    parts = [f'<svg class="am-dial" viewBox="0 0 200 200" role="img" aria-label="{escape(center_label)} 풍향 다이얼" '
             f'focusable="false">',
             f'<circle class="am-ring" cx="{AM_C}" cy="{AM_C}" r="{AM_RING_R}"/>']
    if dir_range and None not in dir_range:
        parts.append(f'<path class="am-range" d="{_am_arc(dir_range[0], dir_range[1], AM_RING_R)}"/>')
    runway_axes = {h % 180 for h in headings}
    for deg in range(0, 360, 10):
        x1, y1 = _am_pt(deg, AM_TICK_R[0])
        x2, y2 = _am_pt(deg, AM_TICK_R[1])
        parts.append(f'<line class="am-tick" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
    for value in range(30, 361, 30):
        x, y = _am_pt(value, AM_LABEL_R)
        cls = "am-label is-runway" if value % 180 in runway_axes else "am-label"
        parts.append(f'<text class="{cls}" x="{x:.2f}" y="{y:.2f}">{value // 10:02d}</text>')
    for axis in sorted(runway_axes):
        x1, y1 = _am_pt(axis, AM_RING_R)
        x2, y2 = _am_pt(axis + 180, AM_RING_R)
        parts.append(f'<line class="am-axis" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
    if direction is not None:
        turn = (direction - 270) % 360
        parts.append(f'<g transform="rotate({turn} {AM_C} {AM_C})">'
                     '<polygon class="am-pointer" points="100,40 108,60 100,54 92,60"/></g>')
    parts.append(f'<rect class="am-center" x="{AM_C - 30}" y="{AM_C - 14}" width="60" height="28" rx="4"/>')
    parts.append(f'<text class="am-center-text" x="{AM_C}" y="{AM_C}">{escape(center_label)}</text>')
    parts.append("</svg>")
    return mark_safe("".join(parts))
