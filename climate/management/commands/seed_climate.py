"""시연용 합성 일 기후자료 생성: python manage.py seed_climate [--start 1991 --end 2025]

기존 기상통계 자료(DailyClimate)를 모두 지우고 다시 만든다. 북한(GTS) 지점은 제외한다.
"""
from datetime import date

from django.core.management.base import BaseCommand
from django.db import transaction

from climate.models import DailyClimate
from climate.synthetic import daily_records
from core.models import Branch, Station


class Command(BaseCommand):
    help = "시연용 합성 일 기후자료(기상통계)를 만듭니다. 기존 기상통계 자료는 삭제 후 재생성합니다."

    def add_arguments(self, parser):
        parser.add_argument("--start", type=int, default=1991, help="시작 연도 (기본 1991)")
        parser.add_argument("--end", type=int, default=2025, help="종료 연도 (기본 2025)")

    def handle(self, *args, **opts):
        start, end = date(opts["start"], 1, 1), date(opts["end"], 12, 31)
        stations = list(Station.objects.exclude(branch=Branch.GTS).order_by("code"))
        with transaction.atomic():
            DailyClimate.objects.all().delete()
            for st in stations:
                DailyClimate.objects.bulk_create(
                    [DailyClimate(station=st, **rec) for rec in daily_records(st, start, end)], batch_size=2000)
        if opts["verbosity"] > 0:
            total = DailyClimate.objects.count()
            self.stdout.write(self.style.SUCCESS(
                f"기상통계 합성 일자료 생성: 지점 {len(stations)}곳 × {start:%Y}~{end:%Y}, 총 {total:,}건"))
