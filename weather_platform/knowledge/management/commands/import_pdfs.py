"""pdf 폴더의 출처 목록(pdf/source_manifest.csv)을 읽어 PDF 본문을 문서저장소에 넣고 검색 색인을 만든다.

사용: python manage.py import_pdfs
- 이미 같은 제목의 문서가 있으면 본문과 색인을 새로 만든다(중복 생성 없음).
- 글자가 거의 없는 PDF(스캔본)는 건너뛴다. 글자 인식(OCR)은 하지 않는다.
"""
import csv
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone
from pypdf import PdfReader

from knowledge.indexer import index_document
from knowledge.models import Document

MAX_CHARS = 300_000  # 문서 한 편의 본문 상한 (아주 긴 교범은 앞부분만 색인)
MIN_CHARS = 200      # 이보다 짧으면 글자가 없는 스캔본으로 본다


class Command(BaseCommand):
    help = "pdf/source_manifest.csv 의 PDF 를 문서저장소에 넣고 색인합니다."

    def handle(self, *args, **opts):
        root = Path(settings.BASE_DIR).parent / "pdf"
        manifest = root / "source_manifest.csv"
        if not manifest.exists():
            self.stderr.write(f"출처 목록이 없습니다: {manifest}")
            return
        done = skipped = 0
        with manifest.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                path = root / row["file"]
                if not path.exists():
                    self.stderr.write(f"파일 없음: {row['file']}")
                    skipped += 1
                    continue
                text = "\n\n".join((p.extract_text() or "").strip() for p in PdfReader(str(path)).pages).strip()
                if len(text) < MIN_CHARS:
                    self.stderr.write(f"글자가 거의 없음(스캔본?): {row['file']}")
                    skipped += 1
                    continue
                body = (f"출처: {row['org']} · {row['url']}\n이용조건: {row['license']}\n\n" + text)[:MAX_CHARS]
                year = int(row["year"]) if (row.get("year") or "").strip().isdigit() else timezone.now().year
                published = timezone.make_aware(datetime(year, 1, 1))
                doc, _ = Document.objects.update_or_create(
                    title=row["title"],
                    defaults=dict(doc_type=row["doc_type"], source=row["org"][:100], published_at=published, body=body),
                )
                n = index_document(doc)
                self.stdout.write(f"{row['title']}: 색인 {n}개 조각")
                done += 1
        self.stdout.write(self.style.SUCCESS(f"완료 {done}편, 건너뜀 {skipped}편"))
