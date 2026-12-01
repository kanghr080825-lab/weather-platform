"""신규 메뉴(항공기상관측, 재난/안전 실황)의 예시(합성) 화면 자료.

실제 관측·통보가 아니다. 데이터원이 연계되기 전까지 화면 구성을 보여 주기 위한 시연값이며,
화면에는 항상 '예시(합성)'으로 표시한다.
- 항공기상관측 대상은 experiments/prediction-ui/live/airports.json 의 고정 목록(민간 15 · 군 6)을 그대로 쓴다.
- 같은 시각(1시간 단위)에는 같은 값이 나오도록 공항·시각으로 난수 씨앗을 정한다.
"""
import json
import random
from datetime import timedelta
from datetime import timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.utils import timezone

AIRPORTS_JSON = Path(settings.BASE_DIR) / "experiments" / "prediction-ui" / "live" / "airports.json"

CATEGORY_LABEL = {"VFR": "시계비행", "MVFR": "한계시계", "IFR": "계기비행", "LIFR": "저한계계기"}


def _hour_now():
    now = timezone.localtime()
    return now.replace(minute=0, second=0, microsecond=0)


def _airports():
    data = json.loads(AIRPORTS_JSON.read_text(encoding="utf-8"))
    return data["airports"]


def _category(vis_m, ceiling_ft):
    ceil = ceiling_ft if ceiling_ft is not None else 99999
    if vis_m < 1600 or ceil < 500:
        return "LIFR"
    if vis_m < 5000 or ceil < 1000:
        return "IFR"
    if vis_m <= 8000 or ceil <= 3000:
        return "MVFR"
    return "VFR"


def _synthetic_metar(ap, at):
    rng = random.Random(f"{ap['icao']}-{at:%Y%m%d%H}")
    wdir = rng.randrange(10, 361, 10)
    wspd = rng.choice([3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 16, 18])
    gust = wspd + rng.choice([8, 10, 12]) if wspd >= 14 and rng.random() < 0.6 else None
    vis = rng.choices([9999, 8000, 6000, 4000, 2500, 1200], weights=[50, 15, 12, 10, 8, 5])[0]
    if vis >= 9999:
        wx = ""
    elif vis >= 6000:
        wx = rng.choice(["HZ", "BR", ""])
    elif vis >= 2500:
        wx = rng.choice(["BR", "-RA", "-SHRA"])
    else:
        wx = rng.choice(["FG", "RA", "+RA"])
    layers = []
    base = rng.choice([8, 12, 15, 20, 25, 30, 40, 50])
    for cover in rng.sample(["FEW", "SCT", "BKN", "OVC"], k=rng.choice([1, 2])):
        layers.append((cover, base))
        base += rng.choice([10, 20, 30])
    layers.sort(key=lambda l: l[1])
    ceiling = next((h * 100 for c, h in layers if c in ("BKN", "OVC")), None)
    temp = rng.randint(2, 14)
    dew = temp - rng.randint(1, 8)
    qnh = rng.randint(1008, 1026)
    cat = _category(vis, ceiling)
    wind = f"{wdir:03d}{wspd:02d}{'G%02d' % gust if gust else ''}KT"
    vis_txt = "9999" if vis >= 9999 else f"{vis:04d}"
    clouds = " ".join(f"{c}{h:03d}" for c, h in layers)
    tt = lambda v: f"M{abs(v):02d}" if v < 0 else f"{v:02d}"
    utc = at.astimezone(dt_timezone.utc)          # METAR 시각은 UTC(Z)
    raw = " ".join(x for x in ["METAR", ap["icao"], f"{utc:%d%H%M}Z",
                               wind, vis_txt, wx, clouds, f"{tt(temp)}/{tt(dew)}", f"Q{qnh}"] if x)
    return {
        "icao": ap["icao"], "name": ap["name"], "kind": "군" if ap["id"].startswith("91") else "민간",
        "wind": f"{wdir:03d}° {wspd}kt" + (f" G{gust}" if gust else ""),
        "vis": "10km+" if vis >= 9999 else f"{vis:,}m", "wx": wx or "없음",
        "clouds": clouds, "ceiling": f"{ceiling:,}ft" if ceiling else "없음",
        "temp": temp, "dew": dew, "qnh": qnh, "cat": cat, "cat_label": CATEGORY_LABEL[cat], "raw": raw,
    }


def air_obs():
    at = _hour_now()
    rows = [_synthetic_metar(ap, at) for ap in _airports()]
    counts = {c: sum(1 for r in rows if r["cat"] == c) for c in CATEGORY_LABEL}
    rng = random.Random(f"pirep-{at:%Y%m%d%H}")
    pick = rng.sample(rows, k=4)
    pireps = []
    for i, r in enumerate(pick):
        kind = rng.choice(["난류", "착빙", "윈드시어", "뇌우 회피"])
        level = rng.choice(["약", "보통", "강"]) if kind != "뇌우 회피" else "보고"
        alt = rng.choice([30, 45, 60, 80, 110, 150, 210, 280])
        pireps.append({
            "time": at - timedelta(minutes=12 + 17 * i), "near": r["name"], "icao": r["icao"],
            "kind": kind, "level": level, "alt": f"FL{alt:03d}" if alt >= 100 else f"{alt * 100:,}ft",
            "ac": rng.choice(["KF-16", "F-15K", "C-130", "KA-1", "B737", "A321"]),
        })
    return {"obs_time": at, "rows": rows, "counts": counts, "cat_labels": CATEGORY_LABEL,
            "pireps": pireps, "airport_count": len(rows)}


REGIONS = ["수도권", "강원영동", "강원영서", "충청", "전라", "경상", "제주"]


def disaster_safety():
    from forecasts.models import WeatherWarning

    at = _hour_now()
    rng = random.Random(f"safety-{at:%Y%m%d%H}")
    warnings = list(WeatherWarning.objects.filter(active=True).order_by("-issued_at")[:8])
    fire = []
    for r in REGIONS:
        idx = rng.randint(20, 95)          # 단계는 지수에서 정한다 (≤40 낮음 · ≤60 보통 · ≤80 높음 · 그 위 매우높음)
        level = "낮음" if idx <= 40 else "보통" if idx <= 60 else "높음" if idx <= 80 else "매우높음"
        fire.append({"region": r, "index": idx, "level": level})
    dust = [{"region": r, "pm10": rng.randint(18, 140), "pm25": rng.randint(8, 70)} for r in REGIONS]
    for d in dust:
        d["grade"] = ("좋음" if d["pm10"] <= 30 else "보통" if d["pm10"] <= 80 else "나쁨" if d["pm10"] <= 150 else "매우나쁨")
    quakes = []
    for i in range(3):
        quakes.append({
            "time": at - timedelta(hours=rng.randint(2, 70), minutes=rng.randint(0, 59)),
            "place": rng.choice(["경북 경주시 남남서쪽 9km", "충북 괴산군 북동쪽 11km", "전북 장수군 북쪽 17km",
                                 "강원 동해시 동북동쪽 52km 해역", "제주 서귀포시 서남서쪽 32km 해역"]),
            "mag": round(rng.uniform(2.0, 3.4), 1), "intensity": rng.choice(["I", "II", "III"]),
        })
    quakes.sort(key=lambda q: q["time"], reverse=True)
    sea = [{"area": a, "wave": round(rng.uniform(0.5, 3.8), 1)} for a in
           ["서해중부 앞바다", "서해남부 앞바다", "남해서부 앞바다", "남해동부 앞바다", "동해중부 앞바다", "동해남부 앞바다", "제주도 앞바다"]]
    lightning = [{"region": r, "count": rng.choice([0, 0, 0, 2, 5, 11, 23])} for r in REGIONS]
    actions = []
    if any(w.kind in ("강풍", "풍랑") for w in warnings):
        actions.append("강풍·풍랑 특보 구역 기지: 주기 항공기 계류 상태와 격납고 문 점검")
    if any(f["level"] in ("높음", "매우높음") for f in fire):
        actions.append("산불 위험 '높음' 이상 지역: 사격·폭발물 훈련 전 산림 화재 위험 재확인")
    if any(d["grade"] in ("나쁨", "매우나쁨") for d in dust):
        actions.append("미세먼지 '나쁨' 지역: 야외 정비·체력단련 시간 조정 검토")
    if any(l["count"] >= 10 for l in lightning):
        actions.append("낙뢰 다발 지역: 급유·무장 장착 작업 중지 기준(반경 8km) 적용")
    if not actions:
        actions.append("특이 위험 요소 없음 — 정상 운영")
    return {"obs_time": at, "warnings": warnings, "fire": fire, "dust": dust, "quakes": quakes,
            "sea": sea, "lightning": lightning, "actions": actions}


def context(slug):
    return air_obs() if slug == "air-obs" else disaster_safety()
