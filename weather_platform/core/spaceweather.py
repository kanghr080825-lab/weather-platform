"""우주기상 예보 종합 (시연용 합성 자료).

R(태양복사폭풍)·S(태양입자폭풍)·G(지자기교란) 등급은 0~5 단계이며, 반일(오전·오후) 단위로 만든다.
같은 날짜·반일에는 항상 같은 값이 나오도록 날짜를 시드로 쓴다. 실제 연계 시 generate_scales 만 교체하면 된다.
"""
import random
from datetime import timedelta

from django.utils import timezone

SCALES = [
    ("R", "태양복사폭풍", "태양 플레어의 X선 복사로 주간 측 전리층이 교란되어 HF 통신이 흡수·두절됩니다."),
    ("S", "태양입자폭풍", "고에너지 양성자가 유입되어 위성 장애와 고위도·고고도 방사선 피폭이 늘어납니다."),
    ("G", "지자기교란", "코로나질량방출(CME) 등으로 지구 자기장이 교란되어 GNSS·통신·레이더 오차가 커집니다."),
]

# 작전 영향 항목: (이름, 설명, R·S·G 등급 → 영향 지수 계산식)
IMPACTS = [
    ("HF 통신", "주간 전리층 흡수(R)와 지자기교란(G)에 따른 HF 감쇠·두절",
     lambda r, s, g: max(r, g - 1)),
    ("UHF 통신", "전리층 섬광(G)에 따른 위성 UHF 신호 페이딩",
     lambda r, s, g: g - 1),
    ("레이더 교란", "태양 전파잡음(R)·오로라 클러터(G)에 따른 탐지 성능 저하",
     lambda r, s, g: max(r - 1, g - 1)),
    ("GNSS 오차", "전리층 총전자수 변동에 따른 위치·시각 오차 증가",
     lambda r, s, g: max(g, r - 1)),
    ("위성 환경", "고에너지 입자(S)·대기 팽창(G)에 따른 위성 장애·궤도 변화",
     lambda r, s, g: max(s, g - 1)),
    ("고고도 우주방사선", "고고도 비행 시 승무원 방사선 피폭 증가",
     lambda r, s, g: s),
]

# 영향 단계 (0~3) — 점 색상과 범례에 쓴다
IMPACT_LEVELS = [("normal", "정상"), ("watch", "관심"), ("caution", "주의"), ("warning", "경계")]

ALERT_STEPS = ["관심", "주의", "경계", "심각"]


def scale_class(level):
    """R/S/G 0~5 등급 → 점 색상 단계."""
    return "normal" if level <= 0 else "watch" if level <= 2 else "caution" if level == 3 else "warning"


def impact_level(value):
    """R/S/G 기반 계산값 → 영향 단계 0~3."""
    return 0 if value <= 0 else 1 if value <= 2 else 2 if value == 3 else 3


def _pick(rng, weights):
    x, acc = rng.random(), 0.0
    for level, w in enumerate(weights):
        acc += w
        if x < acc:
            return level
    return len(weights) - 1


def generate_scales(day, half):
    """시연용 합성 등급. half: 0=오전, 1=오후."""
    rng = random.Random(f"sw-{day.isoformat()}-{half}")
    return {
        "R": _pick(rng, [0.62, 0.24, 0.10, 0.04]),
        "S": _pick(rng, [0.82, 0.13, 0.05]),
        "G": _pick(rng, [0.58, 0.24, 0.12, 0.05, 0.01]),
    }


def alert_step(max_level):
    """우주전파재난 위기경보 단계 (없으면 None). 예보 기간 최대 등급 3 이상부터 발령."""
    if max_level < 3:
        return None
    return ALERT_STEPS[min(max_level - 3, 3)]


def summary(days=4):
    now = timezone.localtime()
    today = now.date()
    cur_half = 0 if now.hour < 12 else 1

    slots = [(today + timedelta(days=d), h) for d in range(days) for h in (0, 1)]
    values = {slot: generate_scales(*slot) for slot in slots}

    # 최근 3일(오늘 현재 반일 포함)
    past = [(today - timedelta(days=d), h) for d in range(3) for h in (0, 1)]
    past = [p for p in past if p <= (today, cur_half)]
    past_max = {k: max(generate_scales(*p)[k] for p in past) for k, _, _ in SCALES}
    current = generate_scales(today, cur_half)

    def cells(level_of):
        return [{"cls": c, "level": lv, "now": slot == (today, cur_half),
                 "past": slot < (today, cur_half)}
                for slot in slots for lv, c in [level_of(values[slot])]]

    scale_rows = [{"code": k, "name": n, "desc": d,
                   "cells": cells(lambda v, k=k: (v[k], scale_class(v[k])))}
                  for k, n, d in SCALES]

    impact_rows = []
    for name, desc, fn in IMPACTS:
        def level_of(v, fn=fn):
            lv = impact_level(fn(v["R"], v["S"], v["G"]))
            return lv, IMPACT_LEVELS[lv][0]
        row = cells(level_of)
        for c in row:
            c["label"] = IMPACT_LEVELS[c["level"]][1]
        impact_rows.append({"name": name, "desc": desc, "cells": row})

    forecast_max = max(v[k] for slot in slots if slot >= (today, cur_half) for v in [values[slot]] for k in "RSG")
    weekdays = "월화수목금토일"
    return {
        "issued": now.replace(hour=6 if now.hour >= 6 else 0, minute=0, second=0, microsecond=0),
        "days": [{"label": f"{(today + timedelta(days=d)).month}월 {(today + timedelta(days=d)).day}일",
                  "weekday": weekdays[(today + timedelta(days=d)).weekday()], "today": d == 0}
                 for d in range(days)],
        "current": [{"code": k, "level": current[k], "cls": scale_class(current[k])} for k, _, _ in SCALES],
        "past_max": [{"code": k, "level": past_max[k], "cls": scale_class(past_max[k])} for k, _, _ in SCALES],
        "alert": alert_step(forecast_max),
        "alert_steps": ALERT_STEPS,
        "scale_rows": scale_rows,
        "impact_rows": impact_rows,
        "impact_levels": IMPACT_LEVELS,
    }
