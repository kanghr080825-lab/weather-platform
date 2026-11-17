"""광명제원: 일출·일몰·항해박명(BMNT/EENT) 계산 (현행 공군작전 > 광명제원 승계).

NOAA 'Almanac for Computers' 근사식 사용 (오차 약 ±1~2분). 월출·월몰·월령은 2단계 구현 예정.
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
