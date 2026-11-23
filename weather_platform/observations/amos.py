"""AMOS 비행단 실황 화면용 값. 저장된 관측 한 건을 표시 문자열과 다이얼 SVG로 바꾼다.

시연 단계에서는 모든 값이 가상 데이터다. 내부 DB 연계 후에도 이 함수의 입력(관측 한 건)만 맞으면 화면은 그대로 쓴다.
"""
from django.utils import timezone

from .svg import amos_dial

MISSING = "-"
MILE_M = 1609.344
RVR_CAP_M = 3200  # 이 값 이상이면 기상정보지원기처럼 '이상'을 붙인다
WEEKDAYS = "월화수목금토일"


def _round(value):
    return None if value is None else round(value)


def _fmt(value, spec):
    return MISSING if value is None else format(value, spec)


def _range(lo, hi):
    return MISSING if lo is None or hi is None else f"{lo:03d} - {hi:03d}"


def _minmax(lo, hi):
    return MISSING if lo is None or hi is None else f"{lo:02d} - {hi:02d}"


def _wind_row(stat):
    return {
        "range": _range(_round(stat.get("lo")), _round(stat.get("hi"))),
        "dir_avg": _fmt(_round(stat.get("avg_dir")), "03d"),
        "spd_avg": _fmt(_round(stat.get("avg_spd")), "02d"),
        "spd_minmax": _minmax(_round(stat.get("spd_min")), _round(stat.get("spd_max"))),
    }


def _end(end, label, headings):
    """활주로 한쪽 끝(MAIN 또는 SUB)의 값과 다이얼."""
    min2, min10 = end.get("min2") or {}, end.get("min10") or {}
    wind_dir = _round(end.get("wind_dir"))
    dir_range = (_round(min2.get("lo")), _round(min2.get("hi")))
    rvr1, rvr10 = end.get("rvr_1min_m"), end.get("rvr_10min_m")
    vis = end.get("visibility_m")
    return {
        "label": label,
        "wind_dir": _fmt(wind_dir, "d"),
        "wind_spd": _fmt(_round(end.get("wind_speed_kt")), "02d"),
        "dial": amos_dial(wind_dir, dir_range, headings, label),
        "min2": _wind_row(min2),
        "min10": _wind_row(min10),
        "mor_m": _fmt(_round(vis), "d"),
        "mor_mile": _fmt(None if vis is None else round(vis / MILE_M, 1), ".1f"),
        "rvr_1min": _fmt(rvr1, "d"),
        "rvr_10min": _fmt(rvr10, "d"),
        "rvr_1min_above": rvr1 is not None and rvr1 >= RVR_CAP_M,
        "rvr_10min_above": rvr10 is not None and rvr10 >= RVR_CAP_M,
        "ceiling1": _fmt(_round(end.get("ceiling_ft")), "d"),
        "ceiling2": _fmt(_round(end.get("ceiling2_ft")), "d"),
    }


def _env(ob, env):
    """두 끝에 공통인 기상 값."""
    return {
        "temp": _fmt(ob.temperature_c, ".1f"),
        "dewpoint": _fmt(ob.dewpoint_c, ".1f"),
        "humidity": _fmt(_round(ob.humidity), "d"),
        "altimeter": _fmt(ob.qnh_inhg, ".2f"),
        "station_pressure": _fmt(env.get("station_pressure_inhg"), ".3f"),
        "sea_pressure": _fmt(env.get("sea_pressure_hpa"), ".1f"),
        "wbgt": _fmt(env.get("wbgt_c"), ".1f"),
        "feels": _fmt(env.get("feels_c"), ".1f"),
        "sdcon": env.get("sdcon") or MISSING,
        "precip_1h": _fmt(ob.precip_mm, ".1f"),
        "precip_day": _fmt(env.get("precip_day_mm"), ".1f"),
    }


def amos_view(station, ob):
    """지점과 최신 AMOS 관측 한 건으로 화면 값을 만든다. 상세 값이 없으면 열의 값으로 대신한다."""
    detail = ob.detail or {}
    main = detail.get("main") or {
        "wind_dir": ob.wind_dir, "wind_speed_kt": ob.wind_speed_kt,
        "visibility_m": ob.visibility_m, "ceiling_ft": ob.ceiling_ft,
    }
    sub = detail.get("sub") or {}
    runways = [r.strip().rstrip("LRC") for r in station.runways.split(",") if r.strip()]
    main_label = runways[0] if runways else MISSING
    sub_label = runways[1] if len(runways) > 1 else MISSING
    t = timezone.localtime(ob.obs_time)
    return {
        "observed_at": f"{t:%Y년 %m월 %d일}({WEEKDAYS[t.weekday()]}) {t:%H:%M:%S} KST",
        "main": _end(main, main_label, station.runway_headings),
        "sub": _end(sub, sub_label, station.runway_headings),
        "env": _env(ob, detail.get("env") or {}),
    }
