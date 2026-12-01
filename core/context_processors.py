from functools import lru_cache

from django.conf import settings
from django.templatetags.static import static
from django.urls import reverse

from .utils import get_profile

# 메뉴: 대메뉴 6개. 항목 = (메뉴명, URL이름, URL인자). 대메뉴 하나에 항목이 하나뿐이면 단일 메뉴다.
# 기존 화면 중 이 목록에 없는 것(수치예보모델, 공군관측 리스트, 조도정보, 해외공수임무, FIRE CODE, 정찰임무)은
# 주소는 그대로 두고 메뉴에서만 뺀다. 신규 메뉴는 core:planned(slug) 로 빈 화면을 띄운다.
MODES = {
    "general": {
        "label": "기상 플랫폼",
        "menu": [
            ("기상실황 모니터링", "dashboard", [("기상실황 모니터링", "core:home", ())]),
            ("기상관측실황", "satellite", [("항공기상관측", "core:planned", ("air-obs",)),
                                    ("위성", "imagery:satellite", ()),
                                    ("레이다", "imagery:radar", ()),
                                    ("AMOS", "observations:amos", ())]),
            ("작전기상지원", "plane", [("비행작전 기상", "operations:opwx", ()),
                                  ("작전영향평가", "operations:impact", ()),
                                  ("재난/안전 실황", "core:planned", ("disaster-safety",))]),
            ("기상예보모델", "model", [("AI기상모델", "graphcast:index", ()),
                                  ("낙뢰예측모델", "forecasts:lightning", ()),
                                  ("유사일기도모델", "core:analog_chart", ())]),
            ("기상통계", "stats", [("기온분석", "climate:temperature", ()),
                               ("강수량분석", "climate:precipitation", ()),
                               ("조건별통계", "climate:conditional", ()),
                               ("다중지점통계", "climate:multi", ()),
                               ("기후분석", "climate:airbase", ())]),
            ("AI 기상비서", "ai", [("브리핑도우미", "briefing:list", ()),
                                ("기상GPT", "knowledge:search", ())]),
        ],
    },
}

# 아직 내용이 없는 신규 메뉴의 빈 화면 안내 (core:planned).
# 이 목록에 없는 slug(airlift, fire-code, recon)는 메뉴에서 뺀 기존 안내 화면으로, 주소만 유지한다.
PLANNED = {
    "air-obs": ("항공기상관측", "기상관측실황",
                "새로 만드는 메뉴입니다. 화면 내용은 정해지는 대로 채웁니다.",
                ["AMOS", "위성", "레이다"]),
    "disaster-safety": ("재난/안전 실황", "작전기상지원",
                        "새로 만드는 메뉴입니다. 화면 내용은 정해지는 대로 채웁니다.",
                        ["비행작전 기상", "작전영향평가"]),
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


@lru_cache(maxsize=1)
def brand_mark():
    """좌측 상단 마크: static/img/afwg_mark.(svg|png|webp|jpg) 가 있으면 그 이미지를 쓴다 (공군기상단 마크)."""
    for ext in ("svg", "png", "webp", "jpg"):
        if (settings.BASE_DIR / "static" / "img" / f"afwg_mark.{ext}").exists():
            return static(f"img/afwg_mark.{ext}")
    return ""


def platform(request):
    path = getattr(request, "path", "")
    groups, _ = _build(MODES["general"]["menu"], path)
    return {
        "PLATFORM_NAME": settings.PLATFORM["NAME"],
        "BRAND_MARK": brand_mark(),
        "UI_MODE": "general",
        "UI_MODES": [],
        "MENU": groups,
        "profile": get_profile(getattr(request, "user", None)),
        "DEMO_AUTO_LOGIN": getattr(settings, "DEMO_AUTO_LOGIN", False),
    }
