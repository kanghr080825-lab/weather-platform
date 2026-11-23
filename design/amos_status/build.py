"""AMOS 실황 상세 화면을 만든다: docs/token.json, sample.json, template.html -> theme.css, index.html.

표준 라이브러리만 쓴다. 실행: python design/amos_status/build.py
색, 크기, 화면 문구는 모두 token.json에서 온다. template.html에 색 코드나 px 값을 직접 쓰면 실패한다.
"""

import html
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKEN_PATH = HERE.parent.parent / "docs" / "token.json"
SAMPLE_PATH = HERE / "sample.json"
TEMPLATE_PATH = HERE / "template.html"
THEME_PATH = HERE / "theme.css"
OUT_PATH = HERE / "index.html"

# 다이얼 기하 (viewBox 200 x 200 기준. 1단위는 화면 1px로 맞춰져 있다)
CENTER = 100
RING_R = 66       # 링 중심선 반지름
TICK_R = (74, 77)  # 눈금 안쪽과 바깥쪽 반지름
LABEL_R = 84      # 숫자 위치 반지름
RUNWAY_VALUES = (180, 360)  # 활주로 양 끝 숫자 (18, 36)에 강조 클래스를 붙인다

PLACEHOLDER_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
VAR_USE_RE = re.compile(r"var\(--([\w-]+)\)")
VAR_DEF_RE = re.compile(r"--([\w-]+):")
COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
PX_RE = re.compile(r"(?<![\w}])\d+(?:\.\d+)?px\b")
SYMBOL_RE = re.compile("[☀-➿■-◿\U0001f300-\U0001faff]")
FORBIDDEN_WORDS = ("실시간",)  # 시연 자료에는 쓰지 않는 말 (brand.md 5장)


def css_vars(tok: dict) -> list[tuple[str, str]]:
    """토큰을 CSS 변수 이름과 값 목록으로 바꾼다. color.theme 키는 app.css와 같은 이름을 쓴다."""
    out = []
    for group, items in tok["color"].items():
        if group == "palette" or group.startswith("_"):
            continue
        for key, val in items.items():
            if key.startswith("_"):
                continue
            name = key.replace("_", "-").lower()
            out.append((name if group == "theme" else f"{group}-{name}", str(val)))
    typo = tok["typography"]
    out += [(f"font-{k}", v) for k, v in typo["font_family"].items()]
    out += [(f"size-{k.replace('_', '-')}", f"{v}px") for k, v in typo["size_px"].items()]
    out.append(("line-height-body", str(typo["line_height"]["body"])))
    out += [(f"tracking-{k}", f"{v}px") for k, v in typo["letter_spacing_px"].items()]
    shape = tok["shape"]
    out += [(f"radius-{k}", f"{v}px") for k, v in shape["radius_px"].items()]
    out.append(("shadow", shape["shadow"]))
    out.append(("motion-fast", f"{shape['motion_ms']['fast']}ms"))
    out.append(("line-px", f"{shape['line_px']}px"))
    layout = tok["layout"]
    out.append(("wrap-max", f"{layout['wrap_max_px']}px"))
    out.append(("gutter-desktop", f"{layout['gutter_px']['desktop']}px"))
    out.append(("gutter-mobile", f"{layout['gutter_px']['mobile']}px"))
    out += [(f"space-{k}", f"{v}px") for k, v in layout["space_px"].items()]
    for key, val in layout["amos_px"].items():
        name = key[:-3] if key.endswith("_px") else key
        out.append((f"amos-{name.replace('_', '-')}", f"{val}px"))
    return out


def build_theme(tok: dict) -> str:
    """theme.css 본문을 만든다."""
    lines = ["/* 생성 파일: docs/token.json에서 design/amos_status/build.py가 만듭니다. 직접 고치지 마세요. */",
             ":root {"]
    lines += [f"  --{name}: {value};" for name, value in css_vars(tok)]
    lines.append("}")
    return "\n".join(lines) + "\n"


def polar(deg: float, radius: float) -> tuple[float, float]:
    """풍향 눈금값(도)을 화면 좌표로 바꾼다. 270도(표기 27)가 위, 360도(표기 36)가 오른쪽, 시계 방향이다."""
    theta = math.radians((deg - 270) % 360)
    return CENTER + radius * math.sin(theta), CENTER - radius * math.cos(theta)


def arc_path(start: float, end: float, radius: float) -> str:
    """눈금값 구간을 링 위의 호 경로로 만든다."""
    x1, y1 = polar(start, radius)
    x2, y2 = polar(end, radius)
    large = 1 if (end - start) % 360 > 180 else 0
    return f"M{x1:.2f} {y1:.2f} A{radius} {radius} 0 {large} 1 {x2:.2f} {y2:.2f}"


def dial_svg(station: dict, label: str) -> str:
    """활주로 기준 풍향 다이얼 SVG를 만든다. 색은 CSS 클래스로만 준다."""
    parts = [f'<svg class="dial" viewBox="0 0 200 200" role="img" aria-label="{html.escape(label)}" '
             f'focusable="false">']
    parts.append(f'<circle class="dial-ring" cx="{CENTER}" cy="{CENTER}" r="{RING_R}"/>')
    lo, hi = station["dial_range"]
    parts.append(f'<path class="dial-range" d="{arc_path(lo, hi, RING_R)}"/>')
    for deg in range(0, 360, 10):
        x1, y1 = polar(deg, TICK_R[0])
        x2, y2 = polar(deg, TICK_R[1])
        parts.append(f'<line class="dial-tick" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
    for value in range(30, 361, 30):
        x, y = polar(value, LABEL_R)
        cls = "dial-label is-runway" if value in RUNWAY_VALUES else "dial-label"
        parts.append(f'<text class="{cls}" x="{x:.2f}" y="{y:.2f}">{value // 10:02d}</text>')
    x1, y1 = polar(180, RING_R)
    x2, y2 = polar(360, RING_R)
    parts.append(f'<line class="dial-axis" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
    turn = (station["wind_dir"] - 270) % 360
    parts.append(f'<g transform="rotate({turn} {CENTER} {CENTER})">'
                 '<polygon class="dial-pointer" points="100,40 108,60 100,54 92,60"/></g>')
    parts.append(f'<rect class="dial-center" x="{CENTER - 30}" y="{CENTER - 14}" width="60" height="28" rx="4"/>')
    parts.append(f'<text class="dial-runway" x="{CENTER}" y="{CENTER}">{station["runway"]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def build_context(tok: dict, sample: dict) -> dict:
    """템플릿이 읽는 값 묶음을 만든다. theme는 index.html 안에 넣어 파일 하나로 열리게 한다."""
    amos = tok["labels"]["amos"]
    stations = sample["stations"]
    return {
        "theme": build_theme(tok),
        "labels": tok["labels"],
        "copy": tok["copy"],
        "layout": tok["layout"],
        "sample": sample,
        "dial": {
            "main": dial_svg(stations["main"], f"{amos['runway_main']} {amos['dial_title']}"),
            "sub": dial_svg(stations["sub"], f"{amos['runway_sub']} {amos['dial_title']}"),
        },
    }


def lookup(context: dict, dotted: str):
    """점으로 이어진 키 경로로 값을 찾는다. 없으면 실패한다."""
    node = context
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"템플릿 키가 token.json 또는 sample.json에 없습니다: {dotted}")
        node = node[part]
    if isinstance(node, (dict, list)):
        raise ValueError(f"값이 아니라 묶음입니다: {dotted}")
    return node


def render(template: str, context: dict) -> str:
    """{{ 키 }} 자리에 값을 넣는다. SVG와 테마 CSS만 이스케이프하지 않는다."""
    def replace(match: re.Match) -> str:
        key = match.group(1)
        text = str(lookup(context, key))
        raw = key.startswith("dial.") or key == "theme"
        return text if raw else html.escape(text, quote=False)
    return PLACEHOLDER_RE.sub(replace, template)


def lint(template: str, page: str, theme: str) -> list[str]:
    """규칙 위반을 찾는다. 템플릿에는 색 코드와 px를 쓰지 않고, 화면 글자에는 이모지와 금지어를 쓰지 않는다."""
    problems = []
    for lineno, line in enumerate(template.splitlines(), 1):
        if PX_RE.search(line):
            problems.append(f"template.html:{lineno}: px 값을 직접 씀 -> 토큰 변수 사용: {line.strip()}")
        if COLOR_RE.search(line):
            problems.append(f"template.html:{lineno}: 색 코드를 직접 씀 -> 토큰 변수 사용: {line.strip()}")
    for match in SYMBOL_RE.finditer(page):
        problems.append(f"index.html: 이모지 또는 장식 기호: {match.group(0)}")
    for word in FORBIDDEN_WORDS:
        if word in page:
            problems.append(f"index.html: 금지어: {word}")
    defined = set(VAR_DEF_RE.findall(theme))
    for name in sorted(set(VAR_USE_RE.findall(page)) - defined):
        problems.append(f"index.html: 정의되지 않은 CSS 변수: --{name}")
    return problems


def main() -> int:
    """화면을 만들고 규칙을 검사한다. 위반이 있으면 파일을 쓰지 않고 1을 돌려준다."""
    tok = json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
    sample = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    theme = build_theme(tok)
    page = render(template, build_context(tok, sample))
    problems = lint(template, page, theme)
    if problems:
        print("\n".join(problems))
        return 1
    THEME_PATH.write_text(theme, encoding="utf-8")
    OUT_PATH.write_text(page, encoding="utf-8")
    print(f"theme.css 변수 {len(css_vars(tok))}개, index.html {len(page)}자. 규칙 검사 통과.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
