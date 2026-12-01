"""관측 상황판(메인) 카드 데이터: 최신 관측 기준 KPI·작전영향 분포·소속별 비교·시간대별 추이."""
import math
from collections import defaultdict
from datetime import timedelta
from statistics import mean

from django.utils import timezone

from forecasts.models import WeatherWarning, forecast_series
from observations.models import Observation

from . import charts, opsviz, viz
from .models import Branch, QCFlag, Station


def _avg(vals, digits=1):
    vals = [v for v in vals if v is not None]
    return round(mean(vals), digits) if vals else None


def _latest_at(obs_by_station, when):
    """지점별 when 시각 이전의 가장 최근 관측."""
    out = {}
    for sid, rows in obs_by_station.items():
        ob = next((o for o in rows if o.obs_time <= when), None)
        if ob:
            out[sid] = ob
    return out


SKY = [("TS", "뇌우", "⛈"), ("SN", "눈", "❄"), ("RA", "비", "☂"), ("DZ", "이슬비", "☂"), ("FG", "안개", "≡"),
       ("BR", "박무", "≡"), ("HZ", "연무", "≡"), ("OVC", "흐림", "☁"), ("BKN", "구름많음", "⛅"),
       ("SCT", "구름조금", "⛅"), ("FEW", "구름조금", "🌤"), ("SKC", "맑음", "☀"), ("CLR", "맑음", "☀")]


def sky_of(*codes):
    """METAR 하늘상태·현천 코드 → (한글, 아이콘). 앞쪽(위험) 우선."""
    text = " ".join(c for c in codes if c)
    for key, label, icon in SKY:
        if key in text:
            return label, icon
    return "맑음", "☀"


def virtual_temp(station, when):
    """지도 라벨용 가상 기온(℃): 위도·일변화 + 지점별 고정 편차. 실측 아님."""
    hour = timezone.localtime(when).hour
    base = 15.5 - (station.lat - 33.3) * 1.9
    diurnal = 4.5 * math.sin(2 * math.pi * (hour - 9) / 24)
    jitter = (sum(map(ord, station.code)) % 31) / 10 - 1.5
    return round(base + diurnal + jitter, 1)


def virtual_weather(station, when):
    """인터넷 조회가 꺼졌거나 실패했을 때 지도에 쓰는 가상 날씨·기온·일강수. 실측 아님.
    일강수는 날짜마다 위치가 바뀌는 강수대(가우스 모양)로 만들어 내삽 화면을 시연한다."""
    local = timezone.localtime(when)
    day = local.toordinal()
    clat = 34.6 + (day % 7) * 0.9                     # 강수대 중심이 날짜마다 남→북으로 옮겨 간다
    clon = 126.4 + (day % 5) * 0.6
    peak = 8 + (day % 4) * 12                          # 8~44mm
    d2 = (station.lat - clat) ** 2 / 1.1 + (station.lon - clon) ** 2 / 2.2
    rain = max(0.0, peak * math.exp(-d2) - 0.8)
    if rain >= 10:
        icon, sky = "rain", "비"
    elif rain >= 1:
        icon, sky = "drizzle", "이슬비"
    else:
        icon, sky = (("clear", "맑음"), ("partly", "구름조금"), ("cloudy", "구름많음"))[(sum(map(ord, station.code)) + day) % 3]
        if (local.hour < 6 or local.hour >= 18) and icon != "cloudy":
            icon += "-night"
    seed = sum(map(ord, station.code)) + day + local.hour
    wind_kt = 3 + seed % 14 + (6 if station.lon > 128.5 else 0)          # 동해안이 조금 더 강하게
    vis_sm = 10.0 if rain < 1 else round(max(0.6, 7 - rain / 5), 1)       # 비가 많을수록 시정이 낮아진다
    return {"temp": virtual_temp(station, when), "icon": icon, "sky": sky, "rain_day": round(rain, 1),
            "wind_kt": wind_kt, "wind_dir": (seed * 37) % 360, "vis_sm": vis_sm}


SEVERE_WX = ("TS", "FG", "SN", "+RA", "GR", "FZ")


def _severity(ob, warning=None):
    """악기상 판정 → (등급 '경고'|'주의'|None, 사유 목록). 시연용 기준값."""
    warn, caution = [], []
    vis, cig, wind, gust = ob.visibility_m, ob.ceiling_ft, ob.wind_speed_kt or 0, ob.gust_kt or 0
    if vis is not None:
        (warn if vis < 1600 else caution if vis < 5000 else []).append(f"저시정 {vis:,.0f}m")
    if cig is not None:
        (warn if cig < 500 else caution if cig < 1500 else []).append(f"낮은 운고 {cig:,.0f}ft")
    if max(wind, gust) >= 35:
        warn.append(f"강풍 {wind:g}kt" + (f" G{gust:g}" if gust else ""))
    elif max(wind, gust) >= 25:
        caution.append(f"강풍 {wind:g}kt" + (f" G{gust:g}" if gust else ""))
    if ob.weather and any(k in ob.weather for k in SEVERE_WX):
        warn.append(f"현천 {ob.weather}")
    elif ob.weather:
        caution.append(f"현천 {ob.weather}")
    if (ob.precip_mm or 0) >= 5:
        caution.append(f"강수 {ob.precip_mm:g}mm/h")
    if warning:
        caution.append(warning)
    return ("경고" if warn else "주의" if caution else None), warn + caution


def _base_station(stations, code, profile):
    airbases = [s for s in stations if s.is_airbase]
    for cand in (code, getattr(getattr(profile, "home_station", None), "code", None), "K-59"):
        hit = next((s for s in airbases if s.code == cand), None)
        if hit:
            return hit
    return airbases[0] if airbases else None


def _obs_forecast(station, ob, ref):
    """관측·예보 카드: 대표 기지의 최신 관측과 오늘·내일 예보 요약."""
    if not station:
        return None
    obs = None
    if ob:
        label, icon = sky_of(ob.weather, ob.clouds)
        obs = {"time": ob.obs_time, "temp": ob.temperature_c, "dew": ob.dewpoint_c, "hum": ob.humidity,
               "wind": f"{ob.wind_dir or 0:03d}° {ob.wind_speed_kt:g}kt" if ob.wind_speed_kt is not None else "-",
               "gust": ob.gust_kt, "vis": ob.visibility_m, "cig": ob.ceiling_ft, "sky": label, "icon": icon,
               "qnh": ob.qnh_inhg, "age_h": round((ref - ob.obs_time).total_seconds() / 3600, 1)}
    points = forecast_series(station, ref, ref + timedelta(hours=48))
    days = []
    start_day = timezone.localtime(ref).date()
    for offset, name in ((0, "오늘"), (1, "내일")):
        day = start_day + timedelta(days=offset)
        pts = [p for p in points if timezone.localtime(p.valid_time).date() == day]
        if not pts:
            continue
        temps = [p.temperature_c for p in pts if p.temperature_c is not None]
        am = [p for p in pts if timezone.localtime(p.valid_time).hour < 12] or pts
        pm = [p for p in pts if timezone.localtime(p.valid_time).hour >= 12] or pts
        worst = lambda ps: sky_of(*[p.sky for p in ps])  # noqa: E731
        vis = [p.visibility_m for p in pts if p.visibility_m is not None]
        days.append({"name": name, "date": day, "min": min(temps) if temps else None, "max": max(temps) if temps else None,
                     "am": worst(am), "pm": worst(pm), "pop": max((p.pop or 0) for p in pts),
                     "vis_min": min(vis) if vis else None,
                     "wind_max": max((p.wind_speed_kt or 0) for p in pts)})
    return {"station": station, "obs": obs, "days": days}


def build(base_code=None, profile=None, region="south"):
    all_stations = list(Station.objects.all())
    # 상황판 지도·차트는 남한 지점만. 북한 GTS 지점은 관측·예보 카드에서만 고른다.
    stations = [s for s in all_stations if s.branch != Branch.GTS]
    nk_stations = sorted((s for s in all_stations if s.branch == Branch.GTS), key=lambda s: -s.lat)
    by_id = {s.id: s for s in stations}
    obs = list(Observation.objects.filter(station__in=stations).order_by("-obs_time"))
    if not obs:
        return {"empty": True}
    ref = obs[0].obs_time
    # QC '오류' 판정 관측(예: 범위 이탈값)은 상황판 차트·통계에서 제외한다
    window = [o for o in obs if o.obs_time > ref - timedelta(hours=24) and o.qc_flag != QCFlag.FAIL]
    obs_by_station = defaultdict(list)
    for o in window:
        obs_by_station[o.station_id].append(o)
    latest = _latest_at(obs_by_station, ref)

    # 관측·예보 (대표 지점): 남한 = 비행장 / 북한 = GTS 지점
    region = "north" if region == "north" and nk_stations else "south"
    if region == "north":
        base = next((s for s in nk_stations if s.code == base_code), None) \
            or next((s for s in nk_stations if s.name == "평양"), nk_stations[0])
        base_ob = base.observations.exclude(qc_flag=QCFlag.FAIL).filter(obs_time__lte=ref).order_by("-obs_time").first()
    else:
        base = _base_station(stations, base_code, profile)
        base_ob = latest.get(base.id) if base else None
    obs_fc = _obs_forecast(base, base_ob, ref)
    airbases = [s for s in stations if s.is_airbase]
    groups = [(Branch.AF, "공군", "#3b9be0"), (Branch.CIVIL, "민간공항", "#7b5ce0"), (Branch.KMA, "기상청", "#2fb67a")]

    # 특보
    warnings = list(WeatherWarning.objects.filter(active=True).order_by("-level", "-issued_at"))

    # 시정 하위 기지
    low_vis = sorted(((by_id[sid].name, o.visibility_m / 1000) for sid, o in latest.items()
                      if o.visibility_m is not None and by_id[sid].is_airbase), key=lambda r: r[1])[:5]

    # 시간대별 추이 (1시간 단위, 최근 24시간)
    hours = [ref.replace(minute=0, second=0, microsecond=0) - timedelta(hours=h) for h in range(23, -1, -1)]
    buckets = defaultdict(list)
    for o in window:
        buckets[o.obs_time.replace(minute=0, second=0, microsecond=0)].append(o)

    def series(field, fn=_avg, filt=None):
        return [fn([getattr(o, field) for o in buckets[h] if filt is None or filt(o)]) for h in hours]

    labels = [timezone.localtime(h).strftime("%H시") for h in hours]
    low_count = [sum(1 for o in buckets[h] if o.visibility_m is not None and o.visibility_m < 5000)
                 if buckets[h] else None for h in hours]
    vis_avg = [_avg([o.visibility_m / 1000 for o in buckets[h] if o.visibility_m is not None]) for h in hours]

    def total(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals), 1) if vals else None

    # 일 최고/최저기온 (전 지점 평균 시계열 기준, KST 날짜별)
    temps = series("temperature_c")
    daily, marks = [], []
    for day in sorted({timezone.localtime(h).date() for h in hours}):
        idx = [i for i, h in enumerate(hours) if timezone.localtime(h).date() == day and temps[i] is not None]
        if not idx:
            continue
        hi, lo = max(idx, key=lambda i: temps[i]), min(idx, key=lambda i: temps[i])
        daily.append({"date": day, "max": temps[hi], "max_at": labels[hi], "min": temps[lo], "min_at": labels[lo]})
        marks += [(hi, f"▲{temps[hi]:g}", "#e0443c")] + ([(lo, f"▼{temps[lo]:g}", "#2f6fe0")] if lo != hi else [])

    # 악기상 기지: 최신 관측이 기준을 넘거나 특보 구역에 든 비행장
    warned = {s.id: f"{w.kind}{w.get_level_display()}" for w in warnings for s in w.stations.all()}
    severe = []
    for s in airbases:
        ob = latest.get(s.id)
        if not ob:
            continue
        lv, why = _severity(ob, warned.get(s.id))
        if lv:
            severe.append({"station": s, "ob": ob, "level": lv, "reasons": why})
    severe.sort(key=lambda r: (r["level"] != "경고", r["station"].name))

    def branch_series(field, scale=1):
        return [(label, color, [_avg([getattr(o, field) / scale for o in buckets[h]
                                      if by_id[o.station_id].branch == code and getattr(o, field) is not None])
                                for h in hours]) for code, label, color in groups]

    last6 = slice(-6, None)
    data = {
        "ref_time": ref,
        "base": base,
        "bases": airbases,
        "nk_bases": nk_stations,
        "region": region,
        "obs_fc": obs_fc,
        "chart_vis_ts": charts.multi_line_chart(labels, branch_series("visibility_m", 1000), height=150),
        "chart_wind_ts": charts.multi_line_chart(labels, branch_series("wind_speed_kt"), height=150),
        "warnings": warnings,
        "warning_count": len(warnings),
        "chart_lowvis": charts.bar_line_chart([n for n, _ in low_vis], [round(v, 1) for _, v in low_vis],
                                              bar_name="시정(km)"),
        "chart_vis": charts.bar_line_chart(labels[last6], low_count[last6], vis_avg[last6],
                                           bar_name="시정 5km 미만 관측 수", line_name="평균 시정(km)"),
        "chart_temp": charts.bar_line_chart(labels, temps, series("humidity"),
                                            bar_name="평균 기온(℃)", line_name="평균 습도(%)",
                                            bar_color="#a9a3e6", line_color="#2f9be0", bar_values=False, marks=marks),
        "daily_temp": daily,
        "severe": severe,
        "chart_wind": charts.bar_line_chart(labels, series("precip_mm", total), series("wind_speed_kt"),
                                            bar_name="강수량 합(mm)", line_name="평균 풍속(kt)",
                                            bar_color="#9d93e0", line_color="#2f9be0", bar_values=False),
    }
    # 카드별로 골라 보는 차트 카탈로그 (core/viz.py)
    data["viz"] = viz.catalog({**data, "latest": latest, "by_id": by_id, "window": window, "buckets": buckets,
                               "hours": hours, "labels": labels, "groups": groups})
    data["viz"] += opsviz.catalog(airbases, latest, ref)  # 작전영향 판단 자료
    data["slots"] = viz.SLOTS
    data["base_map"] = viz.base_map_symbol()
    return data
