from urllib.parse import unquote

from django.conf import settings
from django.urls import NoReverseMatch, reverse

from .utils import get_profile

# 주 메뉴: 설계서.pptx 의 대메뉴·중메뉴 구성 + AI 기상비서.
# (중메뉴, URL 이름 또는 None, 비고) — None 은 '구현 예정' 안내 화면으로 연결된다.
# (소분류명, [중메뉴…]) 형태의 항목은 대메뉴 안의 하위 묶음이다(예: 관측/실황 › 위성/레이다, 야외환경정보).
MENU = [
    ("관측/실황", [
        ("전구실황", "core:home", ""),
        ("공군관측", "observations:current_af", "DB조회"),
        ("AMOS", [
            ("계룡", "observations:amos_gyeryong", "AMOS"),
            ("서산", "observations:amos_seosan", "AMOS"),
            ("김해", "observations:amos_gimhae", "AMOS"),
            ("광주", "observations:amos_gwangju", "AMOS"),
            ("청주", "observations:amos_cheongju", "AMOS"),
        ]),
        ("자동기상관측", "observations:amos", "DB조회"),
        ("민간공항", "observations:current_civil", "DB조회"),
        ("지상일기도", "imagery:surface", "이미지"),
        ("기상청관측", "observations:current_kma", "DB조회"),
        ("고층기상관측", None, "DB조회"),
        ("산악기상관측", None, "DB조회"),
        ("위성/레이다", [
            ("기상위성", "imagery:satellite", "이미지"),
            ("기상레이다", "imagery:radar", "이미지 탐지"),
            ("낙뢰합성영상", None, ""),
        ]),
        ("야외환경정보", [
            ("미세먼지", None, "GIS"),
            ("온도지수", None, ""),
            ("체감온도", None, ""),
            ("오존정보", None, ""),
            ("자외선지수", None, ""),
            ("산불위험지수", None, ""),
            ("대기정체지수", None, ""),
        ]),
    ]),
    ("예보", [
        ("기지예보", "forecasts:taf", "기지 예보(TAF)"),
        ("지도기반예보", "forecasts:mapfc", "지점 지도 위에 위성·레이더 영상 중첩"),
        ("기상전망", "climate:outlook", "월간 기상전망(PPT 슬라이드)"),
        ("기상예보모델", [
            ("GraphCast", None, "AI 기반 전구 예보모델 (구현 예정)"),
            ("KIM", "forecasts:nwp", "기상예보모델 지점 시계열"),
            ("WRF", None, ""),
            ("ECMWF", None, ""),
            ("AI예보", None, "AI 기반 예보"),
        ]),
    ]),
    ("작전기상", [
        ("공군작전", [
            ("비행작전", None, "비행작전 기상지원 (구현 예정)"),
            ("난류/착빙", "operations:pirep", ""),
            ("방공통제기상", None, ""),
            ("조도정보", "operations:sun", ""),
            ("정찰임무", None, ""),
        ]),
        ("지상작전", [
            ("포병기상제원", None, ""),
        ]),
        ("해상작전", [
            ("함포사격기상제원", None, ""),
        ]),
    ]),
    ("AI 기상비서", [  # 기존 '기상분석' 대메뉴(기후·기상자료 합침)를 흡수
        ("데이터분석", "climate:analysis", "시각화, LLM"),
        ("규정·기상이해·관측법 자료", "knowledge:search", "규정·기상이해·관측법 PDF 탑재, 사용자 요구 지식 제공"),
        ("대화형 질의(CUI)", "assistant:chat", ""),
        ("질의 이력", "assistant:history", ""),
    ]),
]

# 사이드 메뉴에 소분류 제목 하나만 링크로 보이는 소분류: (대메뉴, 소분류명). 제목을 누르면 첫 중메뉴로 간다.
LINK_SECTIONS = {("관측/실황", "AMOS")}

# 설계서 메뉴에 없는 기존 화면 — 상단 메뉴에는 넣지 않고 전체메뉴에서만 연결한다.
EXTRA_MENU = ("기타 화면", [
    ("작전영향 평가", "operations:impact", ""),
    ("기상특보", "forecasts:warnings", ""),
    ("전국 오늘·내일 예보", "forecasts:national", ""),
    ("전국 주간예보", "forecasts:weekly", ""),
    ("기상기후 주요기사", "knowledge:board", ""),
    ("예보관 검토·승인", "review:list", ""),
])

def _sections(items):
    """대메뉴 항목을 [(소분류명 또는 '', [(중메뉴, URL 이름, 비고)…])…] 로 나눈다. 항목 순서를 지킨다.
    소분류 사이에 낀 중메뉴는 이름 없는 칸으로 따로 묶여, 소분류 앞뒤로 같은 자리에 나온다."""
    out = []
    for item in items:
        if isinstance(item[1], list):
            out.append((item[0], list(item[1])))
        elif out and out[-1][0] == "":
            out[-1][1].append(item)
        else:
            out.append(("", [item]))
    return out


# 구현 예정 화면 안내용: 중메뉴 → (대메뉴[ › 소분류], 비고)
PLANNED = {label: (f"{group} › {sec}" if sec else group, note)
           for group, items in MENU for sec, sub in _sections(items)
           for label, urlname, note in sub if urlname is None}


def _group(group, items, path):
    sections = []
    for title, sub in _sections(items):
        links = []
        for label, urlname, note in sub:
            try:
                href = reverse(urlname) if urlname else reverse("core:placeholder", args=[label])
            except NoReverseMatch:
                continue
            links.append({"label": label, "href": href, "active": unquote(href) == path, "planned": urlname is None,
                          "section": title})
        if links or title:
            # 링크형 소분류: 사이드 메뉴에는 제목 하나가 링크로 나오고, 하위 메뉴는 상단 소메뉴 탭에서 고른다.
            collapsed = bool(links) and (group, title) in LINK_SECTIONS
            sections.append({"title": title, "links": links, "collapsed": collapsed,
                             "href": links[0]["href"] if links else "#",
                             "active": any(l["active"] for l in links)})
    links = [l for s in sections for l in s["links"]]
    # 대메뉴를 눌렀을 때 가는 곳: 화면이 있는 첫 중메뉴(없으면 첫 중메뉴)
    first = next((l for l in links if not l["planned"]), links[0] if links else None)
    return {"group": group, "sections": sections, "links": links, "href": first["href"] if first else "#",
            "active": any(l["active"] for l in links)}


def _nav(path):
    """상단 메뉴(대메뉴 → [소분류 →] 중메뉴), 전체메뉴 전용 그룹, 현재 위치."""
    nav = [_group(group, items, path) for group, items in MENU]
    extra = _group(*EXTRA_MENU, path)
    current = next(({"group": g["group"], "section": l["section"], "label": l["label"]}
                    for g in nav + [extra] for l in g["links"] if l["active"]), None)
    return nav, extra, current


def platform(request):
    nav, extra, current = _nav(getattr(request, "path", ""))
    return {
        "PLATFORM_NAME": settings.PLATFORM["NAME"],
        "NAV": nav,
        "NAV_EXTRA": extra,
        "NAV_CURRENT": current,
        "NAV_SECTION": next((g for g in nav + [extra] if g["active"]), None),
        "profile": get_profile(getattr(request, "user", None)),
    }
