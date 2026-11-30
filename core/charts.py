"""반응형 차트 데이터 생성 (외부 라이브러리·CDN 없음, 폐쇄망).

서버는 차트 자리(<div class="rchart" data-rchart="종류" data-spec="JSON">)와 데이터 스펙만 HTML 에 담는다.
그리기는 static/js/rchart.js 가 칸의 실제 너비에 맞춰 한다. 막대·선·지도·풍배도·히트맵 등 모든 차트가 같은 방식이다.
스펙이 없거나 자료가 부족하면 빈 문자열을 돌려준다 (화면에서 '자료 없음' 처리).
"""
import json
import math

from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe


def nice_max(v):
    """축 최댓값을 1·2·2.5·5×10^k 로 올림."""
    if v <= 0:
        return 1
    k = 10 ** math.floor(math.log10(v))
    return next(m * k for m in (1, 2, 2.5, 5, 10) if m * k >= v)


def _num(v):
    """JSON 으로 옮길 수 있는 숫자만 남긴다 (None·NaN·무한대는 None)."""
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def chart_html(kind, spec, label="", extra_class=""):
    """차트 자리와 데이터 스펙. kind: bar·multi·line·map·rose·range·grid·stacked·hbars·xbars·scatter·dial"""
    data = escape(json.dumps(spec, ensure_ascii=False, separators=(",", ":")))
    cls = "rchart" + (f" {extra_class}" if extra_class else "")
    return mark_safe(f'<div class="{cls}" data-rchart="{kind}" data-spec="{data}" '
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
    return chart_html("bar", spec, bar_name)


def multi_line_chart(labels, series, *, height=210, band=None, end_labels=True, zero=False):
    """series: [(이름, 색, [값...])] — 끝점에 값 표시(end_labels=False 로 끔).
    band: (하한, 상한, 이름, 색) 음영 구간. zero: 세로축을 0 부터(일수처럼 음수가 없는 값)."""
    vals = [v for _, _, vs in series for v in vs if v is not None]
    if len(labels) < 2 or not vals:
        return ""
    spec = {
        "labels": [str(lab) for lab in labels],
        "series": [{"name": name, "color": color, "values": [_num(v) for v in vs]} for name, color, vs in series],
        "band": [_num(band[0]), _num(band[1]), str(band[2]), band[3]] if band else None,
        "endLabels": bool(end_labels),
        "zero": bool(zero),
        "h": height,
    }
    return chart_html("multi", spec, series[0][0] if series else "")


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
    return chart_html("line", spec, title)
