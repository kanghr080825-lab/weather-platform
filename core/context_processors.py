from functools import lru_cache

from django.conf import settings
from django.templatetags.static import static
from django.urls import reverse

from .utils import get_profile

# 좌측 메뉴: 운용 목적에 따라 일반기상 / 작전기상 두 벌로 구성한다.
# 항목 = (메뉴명, URL이름, URL인자). 신규 메뉴는 core:planned(slug) 로 "준비 중" 화면을 띄운다.
MODES = {
    "general": {
        "label": "일반기상",
        "menu": [
            ("관측 상황판", "dashboard", [("관측 상황판", "core:home", ()),
                                       ("공군관측(리스트)", "observations:current_af", ()),
                                       ("AMOS", "observations:amos", ())]),
            ("위성/레이다", "satellite", [("기상위성", "imagery:satellite", ()), ("레이다", "imagery:radar", ())]),
            ("기상모델", "model", [("수치예보모델", "forecasts:nwp", ()), ("AI기상모델", "core:planned", ("ai-model",)),
                                   ("낙뢰예측모델", "core:planned", ("lightning",))]),
            ("AI기상비서", "ai", [("유사사례검색", "core:planned", ("similar-case",)),
                                     ("유사일기도", "core:planned", ("analog-chart",)),
                                     ("데이터분석", "assistant:chat", ()),
                                     ("자료검색", "knowledge:search", ()),
                                     ("브리핑자료 작성", "core:planned", ("briefing",))]),
        ],
    },
    "ops": {
        "label": "작전기상",
        "menu": [
            ("비행작전", "plane", [("AMOS", "observations:amos", ()), ("작전영향평가", "operations:impact", ())]),
            ("조도정보", "sun", [("조도정보", "operations:sun", ())]),
            ("해외공수임무", "globe", [("해외공수임무", "core:planned", ("airlift",))]),
            ("FIRE CODE", "fire", [("FIRE CODE", "core:planned", ("fire-code",))]),
            ("정찰임무", "eye", [("정찰임무", "core:planned", ("recon",))]),
        ],
    },
}

# 아직 화면이 없는 신규 메뉴의 안내 문구 (core:planned)
PLANNED = {
    "ai-model": ("AI기상모델", "기상모델",
                 "AI 기반 기상예측모델 결과를 수치예보모델과 같은 지점 시계열·영역 표출 형식으로 제공합니다.",
                 ["수치예보모델 화면", "지점 시계열(메테오그램)"]),
    "lightning": ("낙뢰예측모델", "기상모델",
                  "지점·지역별 낙뢰 발생 가능성을 시간대별로 예측해 옥외 작업 중지 판단을 지원합니다.",
                  ["수치예보모델 화면", "작전영향평가"]),
    "similar-case": ("유사사례검색", "AI기상비서",
                     "현재 기상 패턴과 유사한 과거 사례를 찾아 당시 실황·예보·작전영향을 함께 보여줍니다.",
                     ["자료검색", "데이터분석(대화형 질의)"]),
    "analog-chart": ("유사일기도", "AI기상비서",
                     "현재 일기도 배치와 비슷한 과거 일기도를 찾아 당시 실황·예보와 함께 보여줍니다.",
                     ["자료검색", "수치예보모델 화면"]),
    "briefing": ("브리핑자료 작성", "AI기상비서",
                 "과거 브리핑자료를 학습해 현재 실황·예보로 브리핑 초안을 생성하고, 예보관 검토 후 확정합니다.",
                 ["데이터분석(대화형 질의)", "예보관 검토"]),
    "airlift": ("해외공수임무", "작전기상",
                "해외 공수 경로상의 출발·경유·도착 공항 기상과 항로 위험기상을 한 화면에서 판단합니다.",
                ["작전영향평가"]),
    "fire-code": ("FIRE CODE", "작전기상",
                  "기상 조건에 따른 화재위험 등급(FIRE CODE)을 기지별로 산출·표출합니다.",
                  ["공군관측(리스트)"]),
    "recon": ("정찰임무", "작전기상",
              "정찰 임무 지역의 운고·시정·구름량 등 관측 가능 여부를 시간대별로 판단합니다.",
              ["작전영향평가", "기상위성"]),
}


def _build(menu, path):
    groups, paths = [], set()
    for title, icon, items in menu:
        links = []
        for label, name, args in items:
            href = reverse(name, args=args)
            paths.add(href)
            links.append({"label": label, "href": href, "active": path == href})
        groups.append({"title": title, "icon": icon, "links": links, "single": len(links) == 1 and links[0]["label"] == title,
                       "active": any(link["active"] for link in links)})
    return groups, paths


def current_mode(request):
    """세션에 저장된 모드. 단, 지금 화면이 다른 모드에만 있는 메뉴면 그 모드로 표시한다."""
    mode = request.session.get("ui_mode", "general") if hasattr(request, "session") else "general"
    return mode if mode in MODES else "general"


@lru_cache(maxsize=1)
def brand_mark():
    """좌측 상단 마크: static/img/afwg_mark.(svg|png|webp|jpg) 가 있으면 그 이미지를 쓴다 (공군기상단 마크)."""
    for ext in ("svg", "png", "webp", "jpg"):
        if (settings.BASE_DIR / "static" / "img" / f"afwg_mark.{ext}").exists():
            return static(f"img/afwg_mark.{ext}")
    return ""


def platform(request):
    path = getattr(request, "path", "")
    mode = current_mode(request)
    menus = {key: _build(m["menu"], path) for key, m in MODES.items()}
    if path not in menus[mode][1]:
        other = next((k for k, (_, paths) in menus.items() if path in paths), None)
        if other:
            mode = other
    return {
        "PLATFORM_NAME": settings.PLATFORM["NAME"],
        "BRAND_MARK": brand_mark(),
        "UI_MODE": mode,
        "UI_MODES": [(key, m["label"]) for key, m in MODES.items()],
        "MENU": menus[mode][0],
        "profile": get_profile(getattr(request, "user", None)),
    }
