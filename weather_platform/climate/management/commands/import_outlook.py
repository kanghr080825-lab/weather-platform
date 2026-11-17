"""기상전망 PPT 를 명령으로 올린다.

예) python manage.py import_outlook "C:\\자료\\11월전망.pptx" --title "'26년 11월 기상 전망" --period "2026년 11월"
"""
from datetime import date
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from climate.services import create_outlook


class Command(BaseCommand):
    help = "기상전망 PPT 를 슬라이드로 변환해 등록한다."

    def add_arguments(self, parser):
        parser.add_argument("pptx")
        parser.add_argument("--title", required=True)
        parser.add_argument("--period", required=True)
        parser.add_argument("--issued", default=date.today().isoformat(), help="작성일 YYYY-MM-DD")
        parser.add_argument("--author", default="")
        parser.add_argument("--contact", default="")

    def handle(self, *args, **o):
        path = Path(o["pptx"])
        if not path.is_file() or path.suffix.lower() != ".pptx":
            raise CommandError("pptx 파일 경로가 올바르지 않습니다.")
        with open(path, "rb") as fh:
            item = create_outlook(title=o["title"], period=o["period"], issued=date.fromisoformat(o["issued"]),
                                  pptx=File(fh, name=path.name), author=o["author"], contact=o["contact"])
        self.stdout.write(f"{item.title}: {item.get_status_display()} — {item.convert_log}")
