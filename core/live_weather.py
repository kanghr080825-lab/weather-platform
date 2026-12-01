"""인터넷 실시간 기상 (기상실황 모니터링 지도·관측·예보 카드).

- 관측: aviationweather.gov METAR (비행장 ICAO). 그 비행장이 낸 METAR 만 '관측'으로 표시한다.
- 3일 예보·모델 현재값: Open-Meteo (위경도). METAR 가 없는 지점(북한 GTS 등)은 관측을 '자료 없음'으로 두고,
  Open-Meteo 현재값은 '모델 추정(관측 아님)'으로 따로 표시한다. 인근 관측·모델값을 지점 관측처럼 보이지 않게 한다.
- 레이더: RainViewer 합성 레이더 최신 프레임(XYZ 타일). 위성: NASA GIBS Himawari AHI 적외(Band 13) WMS(EPSG:4326).
- 모두 키가 필요 없는 공개 서비스다. 서버에서 조회해 캐시한다(관측 5분 · 예보 15분 · 영상 5분).
- 국방망(폐쇄망)에서는 인터넷을 쓸 수 없으므로 settings.PLATFORM["LIVE_WEATHER"] = False(환경변수 LIVE_WEATHER=0)로 끈다.
"""
import json
import logging
import math
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.conf import settings
from django.core.cache import cache

from .dashboard import sky_of

log = logging.getLogger(__name__)

KST = dt_timezone(timedelta(hours=9))
TIMEOUT = 8
HEADERS = {"User-Agent": "weather-platform/1.0 (demo)"}
METAR_URL = "https://aviationweather.gov/api/data/metar"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
RAINVIEWER_URL = "https://api.rainviewer.com/public/weather-maps.json"
GIBS_WMS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
GIBS_LAYER = "Himawari_AHI_Band13_Clean_Infrared"
RADAR_ZOOM = 7   # RainViewer 타일 확대 단계 (타일 하나 안의 메르카토르 왜곡이 2km 안팎이 되는 단계)

# WMO 날씨 코드(Open-Meteo) → (한글, 아이콘 키). 아이콘 키는 live.js 의 SVG 아이콘 이름이다
WMO = [((0,), "맑음", "clear"), ((1,), "대체로 맑음", "mostly"), ((2,), "구름조금", "partly"), ((3,), "흐림", "overcast"),
       ((45, 48), "안개", "fog"), ((51, 53, 55, 56, 57), "이슬비", "drizzle"), ((61, 63, 65, 66, 67), "비", "rain"),
       ((71, 73, 75, 77), "눈", "snow"), ((80, 81, 82), "소나기", "rain"), ((85, 86), "눈소나기", "snow"),
       ((95, 96, 99), "뇌우", "thunder")]
# METAR 하늘상태 한글(dashboard.sky_of) → 아이콘 키
SKY_ICON = {"맑음": "clear", "구름조금": "partly", "구름많음": "cloudy", "흐림": "overcast", "안개": "fog", "박무": "fog",
            "연무": "fog", "이슬비": "drizzle", "비": "rain", "눈": "snow", "뇌우": "thunder"}
WEEKDAY = "월화수목금토일"
AM_HOURS, PM_HOURS = range(6, 12), range(12, 18)   # 오전 06~11시 · 오후 12~17시 중 가장 궂은 날씨로 아이콘을 정한다


def enabled():
    return settings.PLATFORM.get("LIVE_WEATHER", True)


def _url(url, params=None):
    return f"{url}?{urllib.parse.urlencode(params)}" if params else url


def _fetch(url, params=None, timeout=TIMEOUT):
    """표준 라이브러리로 GET (추가 패키지 없이 동작). HTTP 오류는 예외로 올린다."""
    req = urllib.request.Request(_url(url, params), headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — 고정된 https 주소만 부른다
        return r.read().decode("utf-8")


def _get(url, params, key, ttl):
    data = cache.get(key)
    if data is not None:
        return data
    data = json.loads(_fetch(url, params))
    cache.set(key, data, ttl)
    return data


def wmo(code):
    for codes, label, icon in WMO:
        if code in codes:
            return label, icon
    return "-", "unknown"


def _rh(t, td):
    if t is None or td is None:
        return None
    a, b = 17.625, 243.04
    return round(100 * math.exp(a * td / (b + td)) / math.exp(a * t / (b + t)))


def _vis_m(v):
    """METAR JSON 시정(법정마일, '6+' / '10+' 는 그 이상) → m. 10km 이상은 10000."""
    if v is None:
        return None
    if isinstance(v, str):
        if v.endswith("+"):
            return 10000
        try:
            v = float(v)
        except ValueError:
            return None
    m = v * 1609.34
    return 10000 if m >= 9900 else int(round(m / 100) * 100)


def _wind(d, s, g=None):
    if s is None:
        return "-"
    if s == 0:
        return "고요"
    dtxt = "가변" if d in (None, "VRB") else f"{int(d):03d}°"
    return f"{dtxt} {round(s)}kt" + (f" G{round(g)}" if g else "")


def metar_obs(icao, all_icaos):
    """비행장 METAR → 카드용 관측 값. 없으면 None. 공군 비행장 전체를 한 번에 조회해 같이 캐시한다."""
    ids = ",".join(sorted(set(all_icaos) | {icao}))
    rows = _get(METAR_URL, {"ids": ids, "format": "json"}, f"live:metar:{ids}", 300)
    row = next((r for r in rows if r.get("icaoId") == icao), None)
    if not row:
        return None
    clouds = row.get("clouds") or []
    ceiling = min((c["base"] for c in clouds if c.get("cover") in ("BKN", "OVC", "OVX", "VV") and c.get("base") is not None),
                  default=None)
    sky, _ = sky_of(row.get("wxString") or "", " ".join(c.get("cover", "") for c in clouds), row.get("cover") or "")
    icon = SKY_ICON.get(sky, "clear")
    t, td = row.get("temp"), row.get("dewp")
    when = datetime.fromtimestamp(row["obsTime"], KST) if row.get("obsTime") else None
    return {
        "kind": "METAR", "time": when.strftime("%m.%d %H:%M") if when else "",
        "temp": t, "dew": td, "hum": _rh(t, td), "wind": _wind(row.get("wdir"), row.get("wspd"), row.get("wgst")),
        "vis_m": _vis_m(row.get("visib")), "cig_ft": ceiling, "qnh": round(row["altim"]) if row.get("altim") else None,
        "sky": sky, "icon": icon, "raw": row.get("rawOb", ""), "cat": row.get("fltCat", ""),
    }


def open_meteo(lat, lon):
    params = {
        "latitude": round(lat, 3), "longitude": round(lon, 3), "timezone": "Asia/Seoul", "forecast_days": 3,
        "wind_speed_unit": "kn",
        "current": "temperature_2m,relative_humidity_2m,dew_point_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m,"
                   "weather_code,pressure_msl,visibility",
        "hourly": "weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    }
    return _get(OPEN_METEO_URL, params, f"live:om:{lat:.3f},{lon:.3f}", 900)


def model_now(om):
    c = om.get("current") or {}
    sky, icon = wmo(c.get("weather_code"))
    vis = c.get("visibility")
    return {
        "kind": "MODEL", "time": (c.get("time") or "").replace("T", " ")[5:].replace("-", "."),
        "temp": c.get("temperature_2m"), "dew": c.get("dew_point_2m"), "hum": c.get("relative_humidity_2m"),
        "wind": _wind(c.get("wind_direction_10m"), c.get("wind_speed_10m"), c.get("wind_gusts_10m")),
        "vis_m": None if vis is None else (10000 if vis >= 10000 else int(round(vis / 100) * 100)),
        "cig_ft": None, "qnh": round(c["pressure_msl"]) if c.get("pressure_msl") else None,
        "sky": sky, "icon": icon, "raw": "", "cat": "",
    }


def _worst(by_hour, date, hours):
    """그 시간대 WMO 코드 중 가장 궂은 것(코드가 클수록 궂다: 맑음 0 … 뇌우 95~99)."""
    codes = [by_hour.get(f"{date}T{hh:02d}:00") for hh in hours]
    codes = [c for c in codes if c is not None]
    return max(codes) if codes else None


def three_days(om):
    d, h = om.get("daily") or {}, om.get("hourly") or {}
    by_hour = dict(zip(h.get("time", []), h.get("weather_code", [])))
    days = []
    for i, date in enumerate(d.get("time", [])[:3]):
        dt = datetime.strptime(date, "%Y-%m-%d")
        am, pm = wmo(_worst(by_hour, date, AM_HOURS)), wmo(_worst(by_hour, date, PM_HOURS))
        days.append({
            "name": ("오늘", "내일", "모레")[i], "date": f"{dt.month}/{dt.day}({WEEKDAY[dt.weekday()]})",
            "am": am, "pm": pm, "sky": wmo(d["weather_code"][i])[0],
            "min": d["temperature_2m_min"][i], "max": d["temperature_2m_max"][i],
            "pop": d["precipitation_probability_max"][i],
        })
    return days


def station_live(station, af_icaos):
    """지점 하나의 인터넷 관측 + 3일 예보. 실패한 부분은 errors 에 적고 나머지는 돌려준다."""
    gts = station.branch == "GTS"
    out = {"code": station.code, "name": station.name, "icao": station.icao, "gts": gts,
           "wmo": station.code.replace("GTS-", "") if gts else "",
           "obs": None, "model": None, "days": [], "errors": [],
           "fetched": datetime.now(KST).strftime("%H:%M")}
    if not enabled():
        out["errors"].append("인터넷 조회 꺼짐(LIVE_WEATHER=0)")
        return out
    if station.icao and not gts:
        try:
            out["obs"] = metar_obs(station.icao, af_icaos)
        except Exception as e:  # noqa: BLE001 — 외부 서비스 실패는 화면에 표시만 한다
            log.warning("METAR 조회 실패 %s: %s", station.icao, e)
            out["errors"].append("METAR 조회 실패")
    try:
        om = open_meteo(station.lat, station.lon)
        out["days"] = three_days(om)
        out["model"] = model_now(om)
    except Exception as e:  # noqa: BLE001
        log.warning("Open-Meteo 조회 실패 %s: %s", station.code, e)
        out["errors"].append("예보 조회 실패")
    return out


# ── 지도 겹치기 영상 ──
def _tile_bbox(x, y, z):
    n = 2 ** z
    lon = lambda i: i / n * 360 - 180  # noqa: E731
    lat = lambda j: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * j / n))))  # noqa: E731
    return [lon(x), lat(y + 1), lon(x + 1), lat(y)]   # 서, 남, 동, 북


def _tiles_for(bbox, z):
    w, s, e, n = bbox
    tx = lambda lon: int((lon + 180) / 360 * 2 ** z)  # noqa: E731
    ty = lambda la: int((1 - math.log(math.tan(math.radians(la)) + 1 / math.cos(math.radians(la))) / math.pi) / 2 * 2 ** z)  # noqa: E731
    return [(x, y) for x in range(tx(w), tx(e) + 1) for y in range(ty(n), ty(s) + 1)]


def radar_layer(bbox):
    rv = _get(RAINVIEWER_URL, None, "live:rainviewer", 300)
    frames = (rv.get("radar") or {}).get("past") or []
    if not frames:
        return None
    last = frames[-1]
    base = f'{rv["host"]}{last["path"]}/256'
    tiles = [{"url": f"{base}/{RADAR_ZOOM}/{x}/{y}/2/1_1.png", "bbox": _tile_bbox(x, y, RADAR_ZOOM)}
             for x, y in _tiles_for(bbox, RADAR_ZOOM)]
    return {"time": datetime.fromtimestamp(last["time"], KST).strftime("%H:%M"), "tiles": tiles,
            "source": "RainViewer 합성 레이더"}


def _gibs_latest_time():
    """GIBS GetCapabilities 에서 Himawari 적외 영상의 최신 시각(기본값)을 읽는다(15분 캐시)."""
    t = cache.get("live:gibs:time")
    if t:
        return t
    caps = _fetch(GIBS_WMS, {"SERVICE": "WMS", "REQUEST": "GetCapabilities", "VERSION": "1.3.0"}, timeout=20)
    i = caps.find(f"<Name>{GIBS_LAYER}</Name>")
    m = re.search(r'<Dimension name="time"[^>]*default="([^"]+)"', caps[i:i + 4000]) if i >= 0 else None
    t = m.group(1) if m else ""
    cache.set("live:gibs:time", t, 900)
    return t


def satellite_layer(bbox):
    w, s, e, n = bbox
    t = _gibs_latest_time()
    width = 1000
    height = int(width * (n - s) / (e - w))
    params = {"SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0", "LAYERS": GIBS_LAYER, "STYLES": "",
              "CRS": "EPSG:4326", "BBOX": f"{s},{w},{n},{e}", "WIDTH": width, "HEIGHT": height, "FORMAT": "image/png"}
    if t:
        params["TIME"] = t
    url = _url(GIBS_WMS, params)
    when = ""
    if t:
        when = datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt_timezone.utc).astimezone(KST).strftime("%H:%M")
    return {"time": when, "url": url, "bbox": [w, s, e, n], "source": "NASA GIBS · Himawari 적외(Band 13)"}


def overlays(bbox):
    out = {"radar": None, "satellite": None, "errors": []}
    if not enabled():
        out["errors"].append("인터넷 조회 꺼짐(LIVE_WEATHER=0)")
        return out
    for key, fn in (("radar", radar_layer), ("satellite", satellite_layer)):
        try:
            out[key] = fn(bbox)
        except Exception as e:  # noqa: BLE001
            log.warning("%s 영상 정보 조회 실패: %s", key, e)
            out["errors"].append(f"{key} 조회 실패")
    return out
