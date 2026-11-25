from datetime import date, datetime, time
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from core.models import Classification
from knowledge.indexer import index_document
from knowledge.models import DocType, Document


class Command(BaseCommand):
    help = "Import one PDF as a searchable regulation, preserving PDF page numbers."

    def add_arguments(self, parser):
        parser.add_argument("pdf", type=Path)
        parser.add_argument("--published", required=True, type=date.fromisoformat)
        parser.add_argument("--classification", type=int, choices=Classification.values, required=True)
        parser.add_argument("--drive-id")

    def handle(self, *args, **options):
        path = options["pdf"]
        if path.suffix.lower() != ".pdf" or not path.is_file():
            raise CommandError(f"PDF file not found: {path}")
        try:
            with path.open("rb") as stream:
                pages = [
                    (page.extract_text() or "").replace("\f", "\n").strip()
                    for page in PdfReader(stream).pages
                ]
        except (OSError, PdfReadError) as exc:
            raise CommandError(f"Could not read PDF: {exc}") from exc
        if not any(pages):
            raise CommandError("No text could be extracted. OCR the PDF before importing.")
        missing = [str(i) for i, page in enumerate(pages, start=1) if not page]
        if missing:
            self.stderr.write(f"No text extracted on PDF pages: {', '.join(missing)}")

        published = timezone.make_aware(datetime.combine(options["published"], time.min))
        stored_name = None
        doc = None
        previous_name = None
        source = f"drive:{options['drive_id']}" if options["drive_id"] else None
        try:
            with transaction.atomic():
                candidates = Document.objects.select_for_update().filter(doc_type=DocType.REGULATION)
                if source:
                    candidates = candidates.filter(source=source)
                else:
                    candidates = candidates.filter(title=path.stem, published_at=published)
                doc = candidates.order_by("pk").first()
                if doc is None:
                    doc = Document(title=path.stem, doc_type=DocType.REGULATION, published_at=published)
                if source:
                    doc.source = source
                    doc.title = path.stem
                    doc.published_at = published
                previous_name = doc.attachment.name
                doc.classification = options["classification"]
                doc.body = "\f" + "\f".join(pages)
                with path.open("rb") as stream:
                    doc.attachment.save(path.name, File(stream), save=False)
                stored_name = doc.attachment.name
                doc.save()
                count = index_document(doc)
        except Exception:
            if stored_name and stored_name != previous_name:
                doc.attachment.storage.delete(stored_name)
            raise
        if previous_name and previous_name != stored_name:
            if not Document.objects.filter(attachment=previous_name).exists():
                doc.attachment.storage.delete(previous_name)
        self.stdout.write(self.style.SUCCESS(f"{path.name}: {len(pages)} pages, {count} entries"))
