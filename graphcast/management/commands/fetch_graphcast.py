"""GraphCast 자료 수동 수신: python manage.py fetch_graphcast [--init 2026112412] [--source 로컬.nc]"""

from django.core.management.base import BaseCommand, CommandError

from graphcast import ingest, source


class Command(BaseCommand):
    help = "미국 NOAA 공개 원천에서 GraphCast 예보(최신 또는 지정 초기시각)를 받아 저장합니다."

    def add_arguments(self, parser):
        parser.add_argument("--init", help="초기시각(UTC) YYYYMMDDHH. 생략하면 공개된 최신 회분")
        parser.add_argument("--source", help="내려받지 않고 읽을 로컬 .nc 파일 경로(수동 반입·테스트용)")

    def handle(self, *args, **opts):
        init = ingest.parse_init(opts["init"]) if opts["init"] else None
        if init is None and not opts["source"]:
            init = source.latest_available_init()
            if init is None:
                raise CommandError("공개된 최신 GraphCast 회분을 찾지 못했습니다.")
        if init is None:
            raise CommandError("--source 를 쓸 때는 --init 으로 초기시각도 함께 지정하세요.")
        self.stdout.write(f"초기시각 {init:%Y-%m-%d %H}Z 수신 시작 ({opts['source'] or source.run_url(init)})")
        run = ingest.fetch_run(init, source_path=opts["source"])
        self.stdout.write(self.style.SUCCESS(f"{run.get_status_display()}: {run.message}"))
