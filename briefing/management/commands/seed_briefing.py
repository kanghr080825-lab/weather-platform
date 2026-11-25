"""시연용 샘플 자료: python manage.py seed_briefing

임무 일정·공역·미세먼지·주간 예보를 샘플로 만든다. 날짜는 실행한 날 기준(내일부터)이다.
기존 샘플 자료(같은 종류)는 지우고 다시 만든다. 실제 운영에서는 이 표들을 원천 시스템에서 채운다.
"""
from datetime import date, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from core.models import Station
from operations.models import MissionProfile

from briefing.models import AirQuality, Airspace, Schedule, WeeklyOutlook

# (이름, 경계 [[경도, 위도], …]) — 시연용 개략 사각형
AIRSPACES = [
    ("R-110", [[128.0, 36.9], [128.9, 36.9], [128.9, 37.6], [128.0, 37.6]]),
    ("R-105", [[127.2, 36.2], [127.8, 36.2], [127.8, 36.8], [127.2, 36.8]]),
    ("OP#5", [[125.8, 37.3], [126.4, 37.3], [126.4, 37.9], [125.8, 37.9]]),
    ("11Q", [[127.0, 35.0], [127.6, 35.0], [127.6, 35.6], [127.0, 35.6]]),
    ("A-02", [[126.2, 35.0], [126.6, 35.0], [126.6, 35.4], [126.2, 35.4]]),
    ("울릉", [[129.5, 36.9], [129.9, 36.9], [129.9, 37.3], [129.5, 37.3]]),
]

# (시작, 종료, 기지코드, 판정 임무, 대대, 과목, 공역) — 익일 임무 일정 샘플
SCHEDULE = [
    (time(10, 10), time(15, 30), "K-59", "훈련비행", "155", "FERRY", "TO.청주 FR.청주"),
    (time(10, 12), time(15, 30), "K-38", "훈련비행", "161", "공중사격대회", "R-110"),
    (time(10, 55), time(12, 0), "K-55", "정상비행", "161", "XCAS", "OP#5"),
    (time(12, 45), time(13, 30), "K-1", "훈련비행", "161", "즉응", "11Q"),
    (time(13, 55), time(14, 30), "K-59", "훈련비행", "161", "SA", "R-105"),
    (time(18, 6), time(18, 30), "K-2", "훈련비행", "161", "XINT", "A-02"),
    (time(18, 24), time(18, 32), "K-18", "훈련비행", "155", "공중급유", "울릉"),
]

AIR_QUALITY = [  # (날짜 오프셋, 지역, PM10, PM2.5)
    (0, "수도권", "좋음", "좋음"), (0, "충청", "보통", "좋음"), (0, "영남", "좋음", "보통"),
    (1, "수도권", "보통", "보통"), (1, "충청", "좋음", "좋음"), (1, "영남", "나쁨", "보통"),
]

WEEKLY = [  # (날씨, 바람, 최고, 최저, 강수)
    ("맑음", "북서 3~5m/s", 9, -2, ""),
    ("구름많음", "북 4~6m/s", 14, 4, ""),
    ("비", "남서 5~8m/s", 15, 8, "1~3mm"),
    ("흐림", "서 4~7m/s", 11, 4, ""),
    ("구름많음", "북동 3~5m/s", 13, 1, ""),
    ("맑음", "북서 2~4m/s", 12, -3, ""),
]


def seed(today=None):
    today = today or timezone.localdate()
    tomorrow = today + timedelta(days=1)
    with transaction.atomic():
        Schedule.objects.all().delete()
        Airspace.objects.all().delete()
        AirQuality.objects.all().delete()
        WeeklyOutlook.objects.all().delete()
        for name, points in AIRSPACES:
            Airspace.objects.create(name=name, points=points)
        missions = {m.name: m for m in MissionProfile.objects.all()}
        for i, (start, end, code, mission, unit, subject, airspace) in enumerate(SCHEDULE):
            Schedule.objects.create(date=tomorrow, start=start, end=end, sort=i,
                                    base=Station.objects.filter(code=code).first(),
                                    mission=missions.get(mission), unit=unit, subject=subject, airspace=airspace)
        for offset, region, pm10, pm25 in AIR_QUALITY:
            AirQuality.objects.create(date=today + timedelta(days=offset), region=region, pm10=pm10, pm25=pm25)
        for i, (sky, wind, high, low, precip) in enumerate(WEEKLY):
            WeeklyOutlook.objects.create(date=tomorrow + timedelta(days=i), sky=sky, wind=wind,
                                         high=high, low=low, precip=precip)
    return {"schedule": len(SCHEDULE), "airspace": len(AIRSPACES), "air": len(AIR_QUALITY), "weekly": len(WEEKLY)}


class Command(BaseCommand):
    help = "일일 기상 브리핑 샘플 자료(임무 일정·공역·미세먼지·주간 예보)를 만듭니다."

    def handle(self, *args, **opts):
        counts = seed()
        if opts["verbosity"] > 0:
            self.stdout.write(self.style.SUCCESS(
                f"브리핑 샘플 생성: 임무 {counts['schedule']}건, 공역 {counts['airspace']}개, "
                f"미세먼지 {counts['air']}건, 주간 예보 {counts['weekly']}일 ({date.today():%Y-%m-%d} 기준)"))
