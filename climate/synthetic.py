"""시연용 합성 일 기후자료 생성기. 실제 관측·통계값이 아니다.

지점의 위도·고도·해안 여부로 기후 특성을 정하고, 계절 변화·날씨 변동(AR(1))·강수 발생·온난화 추세를
난수로 흉내 낸다. 지점 코드를 시드로 쓰므로 같은 설정이면 항상 같은 값이 나온다 (시연 결과 재현).
"""
import calendar
import math
import random
from datetime import timedelta

COASTAL = {"RKPK", "RKSI", "RKSS", "RKPC", "RKNN", "RKTP", "RKJK", "RKJJ", "RKPS", "KMA-105"}
SOUTHERN = {"RKPK", "RKPS", "RKJJ", "RKPC", "RKJK"}
EASTERN = {"RKNN", "KMA-105"}
RAIN_SHAPE = [0.4, 0.5, 0.8, 1.0, 1.4, 2.2, 3.0, 2.8, 1.9, 1.0, 0.7, 0.5]  # 월별 강수 분포 (여름 집중)
RAIN_DAY_P = [0.25, 0.25, 0.30, 0.30, 0.35, 0.40, 0.50, 0.50, 0.40, 0.30, 0.30, 0.25]  # 월별 강수일 확률
WARMING_PER_YEAR = 0.03  # ℃/년 (시연용 온난화 추세, 기준 1991년)
FIRST_YEAR = 1991


def _key(station):
    return station.icao or station.code


def _cos_doy(doy, peak):
    """피크 날짜(doy)에서 1이 되는 연주기 값."""
    return math.cos(2 * math.pi * (doy - peak) / 365.25)


def daily_records(station, start, end):
    """station 의 start~end 일자료를 날짜 순서대로 dict 로 낸다 (DailyClimate 필드 이름과 같음)."""
    key = _key(station)
    coastal = key in COASTAL
    base = 14.0 - 0.6 * (station.lat - 36.0) - station.elevation_m / 160  # 연평균 기온 근사
    amp = 12.0 + (0.0 if coastal else 1.8)  # 연교차의 절반
    dtr_base = 7.5 if coastal else 10.0
    rain_year = 1350 + (150 if key in SOUTHERN else 0)  # 연 강수량 (mm)
    wind_base = 2.2 + (1.0 if coastal else 0.0) + (1.5 if key in EASTERN else 0.0)
    humid_offset = 4.0 if coastal else -2.0  # 해안 지점이 내륙보다 습함 (%p)
    shape_total = sum(RAIN_SHAPE)
    rng = random.Random(f"climate-{key}")

    anom = 0.0  # 날씨 변동 (앞날과 이어짐)
    d = start
    while d <= end:
        doy = d.timetuple().tm_yday
        month = d.month
        days_in_month = calendar.monthrange(d.year, month)[1]

        # 강수: 강수일 확률 + 지수분포 강수량 (월 강수 기댓값이 RAIN_SHAPE 를 따르도록)
        wet = rng.random() < RAIN_DAY_P[month - 1]
        rain = rain_1h = 0.0
        if wet:
            mean_amount = rain_year * RAIN_SHAPE[month - 1] / shape_total / (days_in_month * RAIN_DAY_P[month - 1])
            rain = max(0.1, round(rng.expovariate(1 / mean_amount), 1))
            if rng.random() < 0.01:  # 드물게 호우
                rain = round(rain * rng.uniform(3, 6), 1)
            rain_1h = round(rain * rng.uniform(0.25, 0.6), 1)

        # 기온: 연주기 + 날씨 변동 + 온난화 추세 (비 오는 날은 조금 낮음)
        anom = 0.65 * anom + rng.gauss(0, 1.9)
        ta = (base + amp * math.sin(2 * math.pi * (doy - 105) / 365.25) + anom
              + WARMING_PER_YEAR * (d.year - FIRST_YEAR) - (1.0 if wet else 0.0))
        dtr = min(18.0, max(1.5, dtr_base + rng.gauss(0, 1.5) - (3.0 if wet else 0.0)))
        t_max, t_min = ta + dtr / 2, ta - dtr / 2

        # 바람 (겨울에 조금 셈)
        ws = max(0.3, rng.gauss(wind_base + 0.5 * _cos_doy(doy, 20), 0.6))
        ws_max = ws * rng.uniform(1.9, 2.8)
        ws_gust = ws_max * rng.uniform(1.15, 1.45)

        # 습도 (여름에 높고 비 오는 날 더 높음)
        hm = min(98.0, max(35.0, 66 + humid_offset + 9 * _cos_doy(doy, 200) + (6 if wet else 0) + rng.gauss(0, 4)))
        hm_min = max(15.0, hm - rng.uniform(12, 28))

        # 일조 (여름에 길고 비 오는 날 짧음)
        ss = max(0.0, min(13.5, rng.gauss(6.6 + 2.3 * _cos_doy(doy, 172), 1.2)))
        if wet:
            ss *= 0.35

        yield {
            "date": d,
            "ta_avg": round(ta, 1), "ta_max": round(t_max, 1), "ta_min": round(t_min, 1),
            "dtr": round(t_max - t_min, 1),
            "rn_day": round(rain, 1), "rn_max1h": round(rain_1h, 1),
            "ws_avg": round(ws, 1), "ws_max": round(ws_max, 1), "ws_gust": round(ws_gust, 1),
            "hm_avg": round(hm), "hm_min": round(hm_min), "ss_hr": round(ss, 1),
        }
        d += timedelta(days=1)
