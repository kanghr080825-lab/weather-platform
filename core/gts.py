"""북한 GTS(세계기상통신망) 지상관측 지점과 시연용 합성 자료.

지점번호는 WMO 지역번호(47xxx), 좌표는 개략값이다. 실제 운용 시 WMO 지점목록(OSCAR)으로 검증한다.
관측(SYNOP)과 수치예보 지점값은 기존 시연 데이터의 최신 관측 시각에 맞춰 만든다.
"""
import math
import random
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Branch, Station

# (WMO 번호, 이름, 영문, 위도, 경도, 고도m)
GTS_STATIONS = [
    ("47008", "청진", "Chongjin", 41.78, 129.82, 43),
    ("47014", "중강", "Junggang", 41.78, 126.88, 332),
    ("47016", "혜산", "Hyesan", 41.40, 128.17, 714),
    ("47020", "강계", "Kanggye", 40.97, 126.60, 305),
    ("47025", "김책", "Kimchaek", 40.67, 129.20, 23),
    ("47035", "신의주", "Sinuiju", 40.10, 124.38, 7),
    ("47041", "함흥", "Hamhung", 39.93, 127.55, 38),
    ("47055", "원산", "Wonsan", 39.18, 127.43, 36),
    ("47058", "평양", "Pyongyang", 39.03, 125.78, 38),
    ("47069", "해주", "Haeju", 38.03, 125.70, 81),
    ("47068", "개성", "Kaesong", 37.97, 126.57, 70),
]


def is_gts(station):
    return station.branch == Branch.GTS


def _weather(rng, st, t_kst, inland):
    hour = t_kst.hour + t_kst.minute / 60
    temp = (9 - (st.lat - 36.5) * 2.2 - st.elevation_m / 160 + 5.5 * math.sin((hour - 9) / 24 * 2 * math.pi)
            + rng.uniform(-0.6, 0.6))
    wd, ws = rng.choice([290, 300, 320, 340, 360]), rng.uniform(4, 12) + (0 if inland else 4)
    cig = rng.choice([3500, 5000, 8000, 25000])
    vis, wx, rain = 10000, "", 0.0
    if st.lat > 40.5 and rng.random() < .25:  # 북부 산간 약한 눈
        vis, cig, wx = rng.choice([3000, 5000]), rng.choice([1500, 2500]), "-SN"
    if inland and 5 <= t_kst.hour <= 8 and rng.random() < .35:  # 내륙 새벽 박무
        vis, wx = rng.choice([2000, 3500, 4500]), "BR"
    dew = temp - (1.2 if wx else rng.uniform(4, 10))
    return dict(wind_dir=wd, wind_speed_kt=round(ws), gust_kt=None, visibility_m=vis, ceiling_ft=cig,
                clouds=f"5SC{cig // 100:03d}" if cig < 20000 else "1CI250", weather=wx,
                temperature_c=round(temp, 1), dewpoint_c=round(dew, 1),
                humidity=round(100 * math.exp(17.6 * dew / (243 + dew)) / math.exp(17.6 * temp / (243 + temp))),
                qnh_inhg=round(30.18 + rng.uniform(-0.12, 0.12), 2), precip_mm=0.0)


@transaction.atomic
def seed_gts(ref=None, seed=47058):
    """북한 GTS 지점 + 최근 24시간 관측(1시간 간격) + 48시간 예보를 만든다. 이미 있으면 다시 만든다."""
    from forecasts.models import ForecastPoint
    from observations.models import Observation, ObsSource

    if ref is None:
        last = Observation.objects.exclude(station__branch=Branch.GTS).order_by("-obs_time").first()
        ref = last.obs_time if last else timezone.now()
    ref = ref.replace(second=0, microsecond=0)
    rng = random.Random(seed)
    stations = []
    for wmo, name, eng, lat, lon, elev in GTS_STATIONS:
        s, _ = Station.objects.update_or_create(code=f"GTS-{wmo}", defaults=dict(
            icao="", name=name, aliases=f"{eng},{wmo},{name}(북한)", branch=Branch.GTS, lat=lat, lon=lon,
            elevation_m=elev, runways="", is_airbase=False))
        stations.append(s)
    Observation.objects.filter(station__in=stations).delete()
    ForecastPoint.objects.filter(station__in=stations).delete()
    obs, pts = [], []
    issue = ref.replace(minute=0) - timedelta(hours=9)
    for s in stations:
        inland = s.name in {"중강", "혜산", "강계", "평양", "개성"}
        for h in range(24, -1, -1):
            t = ref - timedelta(hours=h)
            obs.append(Observation(station=s, obs_time=t, source=ObsSource.SYNOP,
                                   **_weather(rng, s, timezone.localtime(t), inland)))
        start = ref.replace(minute=0)
        for h in range(0, 49):
            vt = start + timedelta(hours=h)
            w = _weather(rng, s, timezone.localtime(vt), inland)
            sky = "-SN" if w["weather"] == "-SN" else "BR" if w["weather"] == "BR" else ("SKC" if w["ceiling_ft"] > 20000 else "BKN")
            pts.append(ForecastPoint(station=s, model="KIM", issue_time=issue, valid_time=vt,
                                     wind_dir=w["wind_dir"], wind_speed_kt=w["wind_speed_kt"], gust_kt=None,
                                     visibility_m=w["visibility_m"], ceiling_ft=w["ceiling_ft"],
                                     precip_mm=0.4 if sky == "-SN" else 0.0, temperature_c=w["temperature_c"],
                                     pop=60 if sky == "-SN" else 10, sky=sky))
    Observation.objects.bulk_create(obs)
    ForecastPoint.objects.bulk_create(pts)
    return len(stations), len(obs), len(pts)
