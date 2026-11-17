"""기지예보 시연용 자료: 최신 발표 회차(00·12UTC) 기준 N일치 KIM 지점 예보와 기지 TAF 를 '추가'한다.

기존 자료는 지우지 않는다(새 발표 회차가 최신이 되어 화면에 쓰인다). 같은 회차를 다시 만들면 건너뛰고,
--remove 를 주면 이 명령이 만든 같은 회차의 지점 예보를 지운다. 모든 값은 합성 자료다.
"""
import math
import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Branch, Station
from forecasts.models import Forecast, ForecastKind, ForecastPoint

# 일자별(0=오늘) 합성 시나리오: 기온 편차, 풍향, 풍속(kt)
DAY_TEMP = [0.0, 0.5, -1.0, -2.5, -4.5, -5.5, -3.0, -1.0]
DAY_WDIR = [270, 250, 230, 300, 320, 330, 300, 270]
DAY_WSPD = [8, 10, 9, 17, 13, 9, 7, 7]
WEST = {"RKJK", "RKTP", "RKSO", "RKSW", "RKTU", "RKSI", "RKSS", "RKJJ"}   # 서해안·중부 서쪽
INLAND = {"RKTU", "RKTI", "RKTY", "RKNW"}                                 # 내륙 안개 호발
EAST = {"RKNN"}                                                            # 동해안 강풍


def cycle_issue(now):
    return now.replace(minute=0, second=0, microsecond=0, hour=(now.hour // 12) * 12)


class Command(BaseCommand):
    help = "기지예보 시연용 7일 지점 예보(KIM)와 TAF 를 추가합니다."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7)
        parser.add_argument("--remove", action="store_true", help="이번 회차에 추가했던 지점 예보를 지운다")

    def handle(self, *args, **opts):
        now = timezone.now()
        issue = cycle_issue(now)
        existing = ForecastPoint.objects.filter(model="KIM", issue_time=issue)
        if opts["remove"]:
            n, _ = existing.delete()
            self.stdout.write(f"{issue:%m-%d %H}Z 회차 지점 예보 {n}건을 지웠습니다.")
            return
        if existing.exists():
            self.stdout.write(f"{issue:%m-%d %H}Z 회차 자료가 이미 있어 건너뜁니다.")
            return
        stations = list(Station.objects.filter(is_airbase=True))
        pts = []
        for s in stations:
            rng = random.Random(f"{s.icao or s.code}-{issue:%Y%m%d%H}")
            for h in range(0, opts["days"] * 24 + 1):
                pts.append(self.point(s, rng, issue, issue + timedelta(hours=h)))
        ForecastPoint.objects.bulk_create(pts)
        for s in stations:
            if s.branch != Branch.AF:
                continue
            kst = timezone.localtime(now)
            key = s.icao or s.code
            text = (f"TAF {s.icao} {now:%d%H}00Z {now:%d%H}/{(now + timedelta(hours=24)):%d%H} 27008KT 9999 SCT040 "
                    + ("TEMPO -RA BKN020 " if key in WEST else "")
                    + ("BECMG 2022 VRB02KT 2000 BR BKN006 " if key in INLAND else "")
                    + ("27022G34KT " if key in EAST else "") + "(샘플)")
            Forecast.objects.create(kind=ForecastKind.TAF, station=s, title=f"{s.name} TAF", issue_time=now,
                                    valid_from=now, valid_to=now + timedelta(hours=24), text=text)
        self.stdout.write(self.style.SUCCESS(
            f"{issue:%m-%d %H}Z 회차 {len(stations)}개 기지 × {opts['days']}일 지점 예보 {len(pts)}건과 TAF 를 추가했습니다."))

    def point(self, s, rng, issue, vt):
        lt = timezone.localtime(vt)
        day = (lt.date() - timezone.localtime(issue).date()).days
        day = max(0, min(day, len(DAY_TEMP) - 1))
        key = s.icao or s.code
        hour = lt.hour
        temp = (7 + 5.5 * math.sin((hour - 9) / 24 * 2 * math.pi) + (s.lat < 35.5) * 3 - s.elevation_m / 150
                + DAY_TEMP[day] + rng.uniform(-0.4, 0.4))
        wd = DAY_WDIR[day] + rng.choice([-10, 0, 10])
        ws = DAY_WSPD[day] + rng.uniform(-2, 3) + (10 if key in EAST and day <= 2 else 0)
        gust = round(ws + rng.uniform(5, 9)) if ws >= 15 else None
        vis, cig, sky, rain, pop = 10000, rng.choice([5000, 6000, 8000, 25000]), "BKN", 0.0, 10
        if cig > 20000:
            sky = "SKC"
        # 내일 새벽~아침 내륙 복사안개, 5일차에도 한 번 더
        if key in INLAND and day in (1, 5) and 3 <= hour <= 8:
            depth = {3: 5000, 4: 3500, 5: 2200, 6: 1500, 7: 2300, 8: 4000}[hour]
            vis, cig, sky, ws, gust = depth + rng.randint(-200, 200), 400 + (hour - 3) * 300, "BR/FG", 2, None
        # 내일 오후~밤 서해안에서 오는 비, 3일차 한랭전선 비
        if (key in WEST and day == 1 and 13 <= hour <= 22) or (day == 3 and hour <= 11 and (key in WEST or rng.random() < .5)):
            rain = round(rng.uniform(0.3, 1.5) if hour % 5 == 0 else rng.uniform(1.5, 5), 1)
            vis, cig, sky, pop = rng.choice([4000, 5000, 6500]), rng.choice([1500, 2200, 3000]), "-RA", 85
        elif (key in WEST and day == 1 and 10 <= hour < 13) or (day == 3 and 12 <= hour <= 15):
            sky, cig, pop = "BKN", 3500, 45
        return ForecastPoint(station=s, model="KIM", issue_time=issue, valid_time=vt, wind_dir=int(wd) % 360,
                             wind_speed_kt=round(ws), gust_kt=gust, visibility_m=vis, ceiling_ft=cig, precip_mm=rain,
                             temperature_c=round(temp, 1), pop=pop, sky=sky)
