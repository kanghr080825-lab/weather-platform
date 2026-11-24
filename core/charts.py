"""반응형 차트 데이터 생성 (외부 라이브러리·CDN 없음, 폐쇄망).

서버는 차트 자리(<div class="rchart">)와 데이터 스펙(data-spec, JSON)만 HTML 에 담는다.
실제 그리기는 static/js/rchart.js 가 칸의 실제 너비에 맞춰 한다. 그래서 창이나 카드 크기가 바뀌어도
글자 크기는 그대로이고, 눈금·범례·라벨 개수가 너비에 맞춰 다시 정해진다.
스펙이 없거나 자료가 부족하면 빈 문자열을 돌려준다 (화면에서 '자료 없음' 처리).
"""
import json
import math

from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe


def _nice(v):
    """축 최댓값을 1·2·2.5·5×10^k 로 올림. (고정 배치 SVG 를 쓰는 viz.py·opsviz.py 가 사용)"""
    if v <= 0:
        return 1
    k = 10 ** math.floor(math.log10(v))
    return next(m * k for m in (1, 2, 2.5, 5, 10) if m * k >= v)


def _legend(items, width):
    """items: [(이름, 색, 'bar'|'line')] — 상단 가운데 범례 SVG. (고정 배치 SVG 를 쓰는 viz.py·opsviz.py 가 사용)"""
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


def _num(v):
    """JSON 으로 옮길 수 있는 숫자만 남긴다 (None·NaN·무한대는 None)."""
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _placeholder(kind, spec, label):
    data = escape(json.dumps(spec, ensure_ascii=False, separators=(",", ":")))
    return mark_safe(f'<div class="rchart" data-rchart="{kind}" data-spec="{data}" '
                     f'role="img" aria-label="{escape(label or "차트")}"></div>')


def bar_line_chart(labels, bars, line=None, *, bar_name="", line_name="", height=210,
                   bar_color="#93cdf3", line_color="#6c5fd6", bar_values=True, marks=()):
    """막대(왼쪽 축) + 선(오른쪽 축) 혼합 차트. 값이 None 이면 그 칸은 비운다.
    marks: [(막대 번호, 표시 글자, 색)] — 막대 위에 강조 표시(예: 일 최고/최저)."""
    if not len(labels):
        return ""
    spec = {
        "labels": [str(lab) for lab in labels],
        "bars": [_num(v) for v in bars],
        "line": [_num(v) for v in line] if line else None,
        "barName": bar_name, "lineName": line_name,
        "barColor": bar_color, "lineColor": line_color,
        "barValues": bool(bar_values),
        "marks": [[int(i), str(text), color] for i, text, color in marks],
        "h": height,
    }
    return _placeholder("bar", spec, bar_name)


def multi_line_chart(labels, series, *, height=210, band=None, end_labels=True):
    """series: [(이름, 색, [값...])] — 끝점에 값 표시(end_labels=False 로 끔).
    band: (하한, 상한, 이름, 색) 음영 구간."""
    vals = [v for _, _, vs in series for v in vs if v is not None]
    if len(labels) < 2 or not vals:
        return ""
    spec = {
        "labels": [str(lab) for lab in labels],
        "series": [{"name": name, "color": color, "values": [_num(v) for v in vs]} for name, color, vs in series],
        "band": [_num(band[0]), _num(band[1]), str(band[2]), band[3]] if band else None,
        "endLabels": bool(end_labels),
        "h": height,
    }
    return _placeholder("multi", spec, series[0][0] if series else "")


def line_chart(points, *, title="", unit="", height=170, color="#1f6fb2"):
    """points: [(aware datetime, value|None), ...] — 시간 흐름 한 줄 차트."""
    vals = [v for _, v in points if v is not None]
    if len(vals) < 2:
        return ""
    spec = {
        "title": f"{title} ({unit})",
        "values": [_num(v) for _, v in points],
        "t0": timezone.localtime(points[0][0]).strftime("%d일 %H시"),
        "t1": timezone.localtime(points[-1][0]).strftime("%d일 %H시"),
        "color": color,
        "h": height,
    }
    return _placeholder("line", spec, title)
