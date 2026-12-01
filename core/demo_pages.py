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


def _military_airfields():
    """항공기상관측 화면 대상: 플랫폼에 등록된 공군 비행장 전체(지도와 같은 목록, 사용자 요청 2026-12-02).
    민간공항은 이 화면에서 뺀다. 예측 대상 고정 목록(airports.json)은 그대로 둔다."""
    from .models import Branch, Station

    return [{"id": "91" + s.code, "icao": s.icao or s.code, "name": s.name, "code": s.code}
            for s in Station.objects.filter(branch=Branch.AF).order_by("-lat", "lon")]


def air_obs():
    at = _hour_now()
    rows = [{**_synthetic_metar(ap, at), "code": ap["code"]} for ap in _military_airfields()]
    counts = {c: sum(1 for r in rows if r["cat"] == c) for c in CATEGORY_LABEL}
    rng = random.Random(f"pirep-{at:%Y%m%d%H}")
    pick = rng.sample(rows, k=min(4, len(rows)))
    pireps = []
    for i, r in enumerate(pick):
        kind = rng.choice(["난류", "착빙", "윈드시어", "뇌우 회피"])
        level = rng.choice(["약", "보통", "강"]) if kind != "뇌우 회피" else "보고"
        alt = rng.choice([30, 45, 60, 80, 110, 150, 210, 280])
        pireps.append({
            "time": at - timedelta(minutes=12 + 17 * i), "near": r["name"], "icao": r["icao"],
            "kind": kind, "level": level, "alt": f"FL{alt:03d}" if alt >= 100 else f"{alt * 100:,}ft",
            "ac": rng.choice(["KF-16", "F-15K", "F-35A", "FA-50", "C-130", "KT-1"]),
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
    data = {"obs_time": at, "warnings": warnings, "fire": fire, "dust": dust, "quakes": quakes,
            "sea": sea, "lightning": lightning, "actions": actions}
    data.update(assess(data))
    return data


# ── 재난·안전 경계 단계 (플랫폼 산정) ─────────────────────────────
# 국가 위기경보와 같은 4단계(관심·주의·경계·심각) 이름을 쓰지만, 공식 발령이 아니라 아래 기준으로 이 화면이 계산한 값이다.
LEVELS = ("정상", "관심", "주의", "경계", "심각")
LEVEL_KEYS = ("normal", "attention", "caution", "alert", "severe")
BANNER_MIN = 2            # 상황판 경보 띠는 '주의' 이상에서 띄운다
FIRE_LEVEL = {"낮음": 0, "보통": 1, "높음": 2, "매우높음": 3}
DUST_LEVEL = {"좋음": 0, "보통": 0, "나쁨": 1, "매우나쁨": 2}


def _step(value, bounds):
    """bounds = (관심, 주의, 경계, 심각) 하한값. 넘은 단계 수를 돌려준다."""
    return sum(1 for b in bounds if b is not None and value >= b)


def _lv(n):
    return {"level": n, "label": LEVELS[n], "key": LEVEL_KEYS[n]}


def assess(d):
    """위험 요소 6가지의 단계와 전체 단계, 상황 문장, 지역별 표, 상황 일지를 만든다."""
    hz = []
    ws = d["warnings"]
    n_warn = sum(1 for w in ws if w.level == "WARNING")
    lv = 0 if not ws else 4 if n_warn >= 3 else 3 if n_warn else 2
    hz.append({"id": "warn", "icon": "alert", "name": "기상특보", "value": f"{len(ws)}건",
               "where": (f"{ws[0].area} {ws[0].kind}{ws[0].get_level_display()}" + (f" 외 {len(ws) - 1}건" if len(ws) > 1 else "")) if ws else "발효 없음",
               "headline": f"{ws[0].kind}{ws[0].get_level_display()} 등 기상특보 {len(ws)}건" if ws else "", **_lv(lv)})
    top = max(d["fire"], key=lambda f: f["index"])
    lv = FIRE_LEVEL[top["level"]]
    hz.append({"id": "fire", "icon": "fire", "name": "산불 위험", "value": f"{top['index']}", "unit": "지수",
               "where": f"{top['region']} · {top['level']}", "headline": f"산불 위험 {top['level']}({top['region']})", **_lv(lv)})
    top = max(d["dust"], key=lambda x: x["pm10"])
    lv = DUST_LEVEL[top["grade"]]
    hz.append({"id": "dust", "icon": "dust", "name": "미세먼지", "value": f"{top['pm10']}", "unit": "㎍/㎥",
               "where": f"{top['region']} · {top['grade']}", "headline": f"미세먼지 {top['grade']}({top['region']})", **_lv(lv)})
    top = max(d["quakes"], key=lambda q: q["mag"]) if d["quakes"] else None
    lv = _step(top["mag"], (2.0, 3.0, 4.0, 5.0)) if top else 0
    hz.append({"id": "quake", "icon": "quake", "name": "지진", "value": f"M{top['mag']}" if top else "-", "unit": "최대",
               "where": top["place"] if top else "최근 3일 없음", "headline": f"규모 {top['mag']} 지진({top['place']})" if top else "", **_lv(lv)})
    top = max(d["sea"], key=lambda s: s["wave"])
    lv = _step(top["wave"], (2.0, 3.0, 5.0, None))
    hz.append({"id": "sea", "icon": "wave", "name": "해상 파고", "value": f"{top['wave']}", "unit": "m",
               "where": top["area"], "headline": f"파고 {top['wave']}m({top['area']})", **_lv(lv)})
    top = max(d["lightning"], key=lambda x: x["count"])
    lv = _step(top["count"], (1, 10, 30, None))
    hz.append({"id": "bolt", "icon": "bolt", "name": "낙뢰", "value": f"{top['count']}", "unit": "회/h",
               "where": f"{top['region']}" if top["count"] else "관측 없음", "headline": f"낙뢰 {top['count']}회({top['region']})", **_lv(lv)})

    overall = max(h["level"] for h in hz)
    hot = sorted((h for h in hz if h["level"] >= BANNER_MIN), key=lambda h: -h["level"])
    if hot:
        headline = " · ".join(h["headline"] for h in hot[:3]) + (f" 외 {len(hot) - 3}건" if len(hot) > 3 else "")
        message = f"재난·안전 '{LEVELS[overall]}' 단계입니다. 해당 지역 기지는 아래 안전 조치를 확인하십시오."
    else:
        headline, message = "주의 이상의 위험 요소 없음", "정상 운영 단계입니다."

    # 지역별 위험 표: 특보(구역 이름에 지역이 들어간 특보)·산불·미세먼지·낙뢰
    matrix = []
    for i, r in enumerate(REGIONS):
        wl = max((3 if w.level == "WARNING" else 2 for w in ws if r in w.area), default=0)
        f, du, li = d["fire"][i], d["dust"][i], d["lightning"][i]
        cells = [
            {**_lv(wl), "text": next((f"{w.kind}{w.get_level_display()}" for w in ws if r in w.area), "-")},
            {**_lv(FIRE_LEVEL[f["level"]]), "text": f"{f['level']} {f['index']}"},
            {**_lv(DUST_LEVEL[du["grade"]]), "text": f"{du['grade']} {du['pm10']}"},
            {**_lv(_step(li["count"], (1, 10, 30, None))), "text": f"{li['count']}회"},
        ]
        matrix.append({"region": r, "cells": cells, **_lv(max(c["level"] for c in cells))})

    log = [{"time": w.issued_at, "kind": "특보", "text": f"{w.area} {w.kind}{w.get_level_display()} 발표",
            "key": LEVEL_KEYS[3 if w.level == "WARNING" else 2]} for w in ws]
    log += [{"time": q["time"], "kind": "지진", "text": f"{q['place']} 규모 {q['mag']} (최대 진도 {q['intensity']})",
             "key": LEVEL_KEYS[_step(q["mag"], (2.0, 3.0, 4.0, 5.0))]} for q in d["quakes"]]
    log.sort(key=lambda e: e["time"], reverse=True)

    # 안전 조치: 위의 문장(actions)에 해당 위험 요소의 단계를 붙이고, 지진·파고 조치를 더한다
    by_id = {h["id"]: h for h in hz}
    keyword = (("강풍", "warn"), ("산불", "fire"), ("미세먼지", "dust"), ("낙뢰", "bolt"))
    action_items = []
    for a in d["actions"]:
        hid = next((k for word, k in keyword if word in a), None)
        action_items.append({"text": a, **(_lv(by_id[hid]["level"]) if hid else _lv(0))})
    if by_id["quake"]["level"] >= BANNER_MIN:
        action_items.append({"text": "지진 발생 지역 인근 기지: 활주로·유도로·격납고 균열과 연료 시설 누유 점검", **_lv(by_id["quake"]["level"])})
    if by_id["sea"]["level"] >= BANNER_MIN:
        action_items.append({"text": "파고 3m 이상 해역: 해상 탐색구조·저고도 해상 비행 임무 재검토", **_lv(by_id["sea"]["level"])})
    action_items.sort(key=lambda x: -x["level"])

    bars = {
        "fire": [{**f, "grade": f["level"], "pct": f["index"], **_lv(FIRE_LEVEL[f["level"]])} for f in d["fire"]],
        "dust": [{**x, "pct": min(100, round(x["pm10"] / 1.5)), **_lv(DUST_LEVEL[x["grade"]])} for x in d["dust"]],
        "sea": [{**s, "pct": min(100, round(s["wave"] * 20)), **_lv(_step(s["wave"], (2.0, 3.0, 5.0, None)))} for s in d["sea"]],
        "bolt": [{**x, "pct": min(100, round(x["count"] / 30 * 100)), **_lv(_step(x["count"], (1, 10, 30, None)))} for x in d["lightning"]],
    }
    return {"overall": _lv(overall), "hazards": hz, "hot": hot, "headline": headline, "message": message,
            "matrix": matrix, "log": log[:6], "bars": bars, "levels": [_lv(i) for i in range(1, 5)],
            "action_items": action_items}


def disaster_brief():
    """상황판 경보 띠: '주의' 이상이면 단계·문장·위험 요소를 돌려준다. 그 아래면 None."""
    d = disaster_safety()
    if d["overall"]["level"] < BANNER_MIN:
        return None
    return {"overall": d["overall"], "headline": d["headline"], "hot": d["hot"][:4], "obs_time": d["obs_time"]}


def context(slug):
    return air_obs() if slug == "air-obs" else disaster_safety()
