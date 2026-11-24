"""AMOS 풍향·풍속 다이얼 (현행 기상정보지원기 AMOS 화면 승계).

다이얼은 데이터 스펙만 만들고 그리기는 static/js/rchart.js 가 맡는다(칸 너비에 맞춰 크기 조절).
"""
from core import charts


def wind_dial(direction, speed, runways):
    spec = {
        "dir": None if direction is None else int(direction),
        "speed": None if not speed else float(speed),
        "runways": sorted({int(h) % 180 for h in runways}),
    }
    return charts.chart_html("dial", spec, "풍향 풍속", extra_class="dialwrap")
