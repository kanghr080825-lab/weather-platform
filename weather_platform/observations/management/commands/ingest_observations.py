"""관측자료 수집 파이프라인 (설계서 4.2: 수집 → QC → 표준화 → 저장 → 색인).

CSV 열 예시 (현행 체계 내보내기 형식을 가정):
  station,time_kst,wind_dir,wind_ms,gust_ms,vis_m,ceiling_ft,temp_c,dew_c,rh,qnh_hpa,rain_mm,weather,source

표준화 규칙
- 시간: KST → UTC
- 풍속: m/s → kt, 기압: hPa → inHg
- 지점: 기지코드·ICAO·지점명·별칭 어느 것이든 매핑
사용: python manage.py ingest_observations sample_data/obs_sample.csv
"""
import csv
from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from core.models import Station
from observations.models import Observation
from observations.qc import run_qc

KST = ZoneInfo("Asia/Seoul")
MS_TO_KT = 1.943844
HPA_TO_INHG = 0.0295300


def _f(v):
    v = (v or "").strip()
    if v in ("", "-", "NA", "///"):
        return None
    return float(v)


def find_station(key):
    key = key.strip()
    st = Station.objects.filter(Q(code=key) | Q(icao__iexact=key) | Q(name=key)).first()
    if st:
        return st
    for s in Station.objects.exclude(aliases=""):
        if key in [a.strip() for a in s.aliases.split(",")]:
            return s
    return None


class Command(BaseCommand):
    help = "CSV 관측자료를 표준화·QC 후 적재합니다."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, path, **opts):
        try:
            fh = open(path, encoding="utf-8-sig", newline="")
        except OSError as e:
            raise CommandError(e)
        saved = skipped = flagged = 0
        with fh:
            for row in csv.DictReader(fh):
                station = find_station(row.get("station", ""))
                if not station:
                    skipped += 1
                    self.stderr.write(f"지점 매핑 실패: {row.get('station')}")
                    continue
                t_kst = datetime.strptime(row["time_kst"].strip(), "%Y-%m-%d %H:%M").replace(tzinfo=KST)
                wind = _f(row.get("wind_ms"))
                gust = _f(row.get("gust_ms"))
                qnh = _f(row.get("qnh_hpa"))
                ob = Observation(
                    station=station,
                    obs_time=t_kst.astimezone(ZoneInfo("UTC")),
                    source=(row.get("source") or "ASOS").strip().upper(),
                    wind_dir=int(_f(row.get("wind_dir"))) if _f(row.get("wind_dir")) is not None else None,
                    wind_speed_kt=round(wind * MS_TO_KT, 1) if wind is not None else None,
                    gust_kt=round(gust * MS_TO_KT, 1) if gust is not None else None,
                    visibility_m=_f(row.get("vis_m")),
                    ceiling_ft=_f(row.get("ceiling_ft")),
                    temperature_c=_f(row.get("temp_c")),
                    dewpoint_c=_f(row.get("dew_c")),
                    humidity=_f(row.get("rh")),
                    qnh_inhg=round(qnh * HPA_TO_INHG, 2) if qnh is not None else None,
                    precip_mm=_f(row.get("rain_mm")),
                    weather=(row.get("weather") or "").strip(),
                )
                prev = station.observations.filter(source=ob.source, obs_time__lte=ob.obs_time).first()
                flag, _ = run_qc(ob, previous=prev)
                flagged += flag != "pass"
                Observation.objects.update_or_create(
                    station=station, obs_time=ob.obs_time, source=ob.source,
                    defaults={f.name: getattr(ob, f.name) for f in Observation._meta.fields
                              if f.name not in ("id", "station", "obs_time", "source")},
                )
                saved += 1
        self.stdout.write(self.style.SUCCESS(f"적재 {saved}건 (QC 이상 {flagged}건), 지점 미매핑 {skipped}건"))
