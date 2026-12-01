"""작전기상 › 비행기지 작전기상: 공군 비행기지 12곳 전체 현황.

자료는 `data/airbase_overview.json` 스냅샷이다(rokaf-opwx '전체 현황'의 예시(합성) 값).
iframe 이나 다른 서버 없이 이 서버에서 표·지도·지표를 그린다. 자료를 바꾸려면 JSON 을 고쳐 쓴다.
"""
import json
import math
from functools import lru_cache
from pathlib import Path

from django.utils.html import escape
from django.utils.safestring import mark_safe

DATA_FILE = Path(__file__).resolve().parent / "data" / "airbase_overview.json"
PROVINCES_FILE = Path(__file__).resolve().parent.parent / "static" / "data" / "kostat_provinces_2013.json"
# 지도 범위 (서, 남, 동, 북): 한반도 남부를 크게 보이도록 MAP_BBOX 보다 좁게 잡았다
VIEW_BBOX = (125.3, 33.0, 129.8, 38.7)

# 색상 등급 (NATO 비행장 색상 등급, 시정·운고 기준)
GRADE_COLORS = {"BLU": "#1f6fd1", "WHT": "#c9d1da", "GRN": "#2e9d4f",
                "YLO": "#f2c014", "AMB": "#f08c00", "RED": "#d62728"}
NO_HAZARD = {"", "-", "없음"}
TABLE_HEAD = ["기지", "관측", "자료", "등급", "비행", "기온(°C)", "바람", "측풍(kt)", "시정", "운고",
              "위험요소", "6h 비행불가 최대", "6h 뇌우 최대"]


@lru_cache(maxsize=1)
def snapshot():
    """스냅샷을 읽는다. 파일이 없거나 깨졌으면 None (화면에는 '자료 없음')."""
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("bases") else None


def kpis(bases):
    total = len(bases)
    return [
        {"label": "정상 비행 가능 기지", "value": f"{sum(b['flight'] == '가능' for b in bases)} / {total}"},
        {"label": "위험요소 관측 기지", "value": sum(b["hazards"] not in NO_HAZARD for b in bases)},
        {"label": "6시간 내 비행불가 위험(≥30%)", "value": sum(b["p6_nofly"] >= 30 for b in bases)},
        {"label": "6시간 내 뇌우 위험(≥20%)", "value": sum(b["p6_ts"] >= 20 for b in bases)},
    ]


def table_rows(bases):
    rows = []
    for b in bases:
        rows.append({
            "name": b["name"], "obs": b["obs"], "source": b["source"],
            "grade": b["grade"], "color": GRADE_COLORS.get(b["grade"], "#c9d1da"),
            "flight": b["flight"], "temp": f"{b['temp_c']:.1f}",
            "wind": f"{b['wind_deg']:03d}° {b['wind_ms']:.1f} m/s", "crosswind": b["crosswind_kt"],
            "visibility": f"{b['visibility_km']:.1f} km",
            "ceiling": "없음" if b["ceiling_ft"] is None else f"{b['ceiling_ft']:,} ft",
            "hazards": b["hazards"] if b["hazards"] not in NO_HAZARD else "없음",
            "p6_nofly": b["p6_nofly"], "p6_ts": b["p6_ts"],
        })
    return rows


@lru_cache(maxsize=1)
def _province_paths():
    """통계청 시도 경계를 SVG path 문자열로 (지도 투영은 map.js 와 같은 식)."""
    W, S, E, N = VIEW_BBOX
    K = math.cos(math.radians((S + N) / 2)) * 100
    try:
        geo = json.loads(PROVINCES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    paths = []
    for feature in geo.get("features", []):
        geom = feature["geometry"]
        polygons = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        for poly in polygons:
            for ring in poly:
                pts = " L".join(f"{(lon - W) * K:.1f},{(N - lat) * 100:.1f}" for lon, lat in ring)
                paths.append(f"M{pts} Z")
    return "".join(f'<path d="{d}"/>' for d in paths)


def map_svg(bases):
    W, S, E, N = VIEW_BBOX
    K = math.cos(math.radians((S + N) / 2)) * 100
    width, height = (E - W) * K, (N - S) * 100
    marks = []
    for b in bases:
        x, y = (b["lon"] - W) * K, (N - b["lat"]) * 100
        color = GRADE_COLORS.get(b["grade"], "#c9d1da")
        marks.append(
            f'<g class="ab-pt"><title>{escape(b["name"])} · {escape(b["grade"])} · {escape(b["flight"])}</title>'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{color}"/>'
            f'<text x="{x + 9:.1f}" y="{y + 4:.1f}">{escape(b["name"])}</text></g>')
    return mark_safe(
        f'<svg id="abMap" viewBox="0 0 {width:.1f} {height:.1f}" role="img" '
        f'aria-label="공군 비행기지 12곳 위치와 색상 등급">'
        f'<rect class="ab-sea" x="0" y="0" width="{width:.1f}" height="{height:.1f}"/>'
        f'<g class="ab-land">{_province_paths()}</g>'
        f'<g class="ab-pts">{"".join(marks)}</g></svg>')


def context():
    snap = snapshot()
    if snap is None:
        return {"missing": True, "kpis": [], "rows": [], "head": TABLE_HEAD, "map": "",
                "ref_label": "", "grades": GRADE_COLORS}
    bases = snap["bases"]
    return {"missing": False, "kpis": kpis(bases), "rows": table_rows(bases), "head": TABLE_HEAD,
            "map": map_svg(bases), "ref_label": snap.get("ref_time_label", ""), "grades": GRADE_COLORS,
            "source_note": snap.get("source", "")}
