"""광명제원: 일출·일몰·항해박명(BMNT/EENT) 계산 (현행 공군작전 > 광명제원 승계).

NOAA 'Almanac for Computers' 근사식 사용 (오차 약 ±1~2분).
월출·월몰·월령은 Astronomical Almanac 의 저정밀 달 위치식(위치 오차 약 0.3°)으로 계산한다(월출입 오차 수 분).
"""
import math
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ZENITH = {"official": 90.833, "civil": 96.0, "nautical": 102.0}


def _event(day: date, lat, lon, zenith, rising, utc_offset=9):
    n = day.timetuple().tm_yday
    lng_hour = lon / 15
    t = n + ((6 if rising else 18) - lng_hour) / 24
    m = 0.9856 * t - 3.289
    l = (m + 1.916 * math.sin(math.radians(m)) + 0.020 * math.sin(math.radians(2 * m)) + 282.634) % 360
    ra = math.degrees(math.atan(0.91764 * math.tan(math.radians(l)))) % 360
    ra = (ra + (math.floor(l / 90) * 90 - math.floor(ra / 90) * 90)) / 15
    sin_dec = 0.39782 * math.sin(math.radians(l))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = (math.cos(math.radians(zenith)) - sin_dec * math.sin(math.radians(lat))) / (cos_dec * math.cos(math.radians(lat)))
    if not -1 <= cos_h <= 1:
        return None
    h = (360 - math.degrees(math.acos(cos_h))) if rising else math.degrees(math.acos(cos_h))
    t_local = h / 15 + ra - 0.06571 * t - 6.622
    ut = (t_local - lng_hour) % 24
    local = (ut + utc_offset) % 24
    return datetime.combine(day, time(0), tzinfo=KST) + timedelta(hours=local)


def _jd(dt):
    return dt.timestamp() / 86400.0 + 2440587.5


def _moon_position(jd):
    """(적경°, 적위°, 황경°, 황위°, 시차°) — Astronomical Almanac 저정밀식."""
    t = (jd - 2451545.0) / 36525.0
    s = lambda a, b: math.sin(math.radians(a + b * t))
    c = lambda a, b: math.cos(math.radians(a + b * t))
    lam = (218.32 + 481267.881 * t + 6.29 * s(135.0, 477198.87) - 1.27 * s(259.3, -413335.36) + 0.66 * s(235.7, 890534.22)
           + 0.21 * s(269.9, 954397.74) - 0.19 * s(357.5, 35999.05) - 0.11 * s(186.5, 966404.03)) % 360
    beta = 5.13 * s(93.3, 483202.02) + 0.28 * s(228.2, 960400.89) - 0.28 * s(318.3, 6003.15) - 0.17 * s(217.6, -407332.21)
    par = 0.9508 + 0.0518 * c(135.0, 477198.87) + 0.0095 * c(259.3, -413335.36) + 0.0078 * c(235.7, 890534.22) + 0.0028 * c(269.9, 954397.74)
    lr, br = math.radians(lam), math.radians(beta)
    l = math.cos(br) * math.cos(lr)
    m = 0.9175 * math.cos(br) * math.sin(lr) - 0.3978 * math.sin(br)
    n = 0.3978 * math.cos(br) * math.sin(lr) + 0.9175 * math.sin(br)
    return math.degrees(math.atan2(m, l)) % 360, math.degrees(math.asin(n)), lam, beta, par


def _sun_longitude(jd):
    d = jd - 2451545.0
    g = math.radians((357.528 + 0.9856003 * d) % 360)
    return (280.460 + 0.9856474 * d + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360


def moon_phase(when):
    """시각 when 의 (조명률 0~1, 월령(일), 차오르는 중인가)."""
    jd = _jd(when)
    _, _, lam, beta, _ = _moon_position(jd)
    elong = (lam - _sun_longitude(jd)) % 360
    cos_psi = math.cos(math.radians(beta)) * math.cos(math.radians(elong))
    return (1 - cos_psi) / 2, elong / 360 * 29.530589, elong < 180


def _moon_altitude(when, lat, lon, h0=None):
    jd = _jd(when)
    ra, dec, _, _, par = _moon_position(jd)
    lha = math.radians((280.46061837 + 360.98564736629 * (jd - 2451545.0) + lon - ra) % 360)
    p, d = math.radians(lat), math.radians(dec)
    alt = math.degrees(math.asin(math.sin(p) * math.sin(d) + math.cos(p) * math.cos(d) * math.cos(lha)))
    return alt - (0.7275 * par - 0.5667)  # 월출입 기준고도(시차·대기굴절 보정) 대비 고도


def moon_info(day, lat, lon):
    """day(KST 날짜)의 월출·월몰(월출 뒤 첫 월몰, 다음날 새벽일 수 있음)과 저녁 18시 기준 조명률·월령.

    반환: {"rise", "set", "illum"(%), "age", "waxing"} — 해당 사건이 없으면 None.
    """
    start = datetime.combine(day, time(0), tzinfo=KST)
    step = timedelta(minutes=10)
    times = [start + step * i for i in range(0, 6 * 40)]  # 40시간
    alts = [_moon_altitude(t, lat, lon) for t in times]
    rises, sets = [], []
    for i in range(1, len(times)):
        a, b = alts[i - 1], alts[i]
        if (a < 0) != (b < 0):
            t = times[i - 1] + step * (a / (a - b))
            (rises if b > a else sets).append(t)
    rise = next((t for t in rises if t.date() == day), None)
    after = rise or start
    moonset = next((t for t in sets if t >= after), None)
    illum, age, waxing = moon_phase(datetime.combine(day, time(18), tzinfo=KST))  # 저녁 18시 기준
    return {"rise": rise, "set": moonset, "illum": round(illum * 100), "age": age, "waxing": waxing}


def sun_table(lat, lon, year, month):
    rows = []
    day = date(year, month, 1)
    while day.month == month:
        sunrise = _event(day, lat, lon, ZENITH["official"], True)
        sunset = _event(day, lat, lon, ZENITH["official"], False)
        transit = sunrise + (sunset - sunrise) / 2 if sunrise and sunset else None
        rows.append({
            "date": day,
            "bmnt": _event(day, lat, lon, ZENITH["nautical"], True),
            "civil_begin": _event(day, lat, lon, ZENITH["civil"], True),
            "sunrise": sunrise, "transit": transit, "sunset": sunset,
            "civil_end": _event(day, lat, lon, ZENITH["civil"], False),
            "eent": _event(day, lat, lon, ZENITH["nautical"], False),
        })
        day += timedelta(days=1)
    return rows
