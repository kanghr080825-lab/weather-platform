from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from pypdf import PdfReader, PdfWriter

from core.models import Classification


PDF_SOURCE = "localLLM_data"
DOCUMENTS = {
    "고층기상관측지침(2026.1).pdf": (date(2026, 1, 1), 202),
    "예보업무규정(2025.6.13.).pdf": (date(2025, 6, 13), 43),
    "항공기상관측지침(20240611).pdf": (date(2024, 6, 11), 50),
    "항공기후통계지침(20240604).pdf": (date(2024, 6, 4), 68),
}
SURFACE = "지상기상관측지침(2026.3.)"
SURFACE_PARTS = [(f"{SURFACE}_p001-164.pdf", 164), (f"{SURFACE}_p165-329.pdf", 165)]


class Command(BaseCommand):
    help = "Restore the five approved PDFs from the repository into the deployment."

    def handle(self, *args, **options):
        if settings.DEMO_AUTO_LOGIN:
            raise CommandError("Disable demo auto-login before importing restricted PDFs.")
        directory = Path(settings.BASE_DIR) / PDF_SOURCE
        for name, expected in [*SURFACE_PARTS, *((name, count) for name, (_, count) in DOCUMENTS.items())]:
            path = directory / name
            if not path.is_file() or len(PdfReader(path).pages) != expected:
                raise CommandError(f"Missing PDF or unexpected page count: {name}")

        with TemporaryDirectory() as output:
            merged = Path(output) / f"{SURFACE}.pdf"
            writer = PdfWriter()
            for name, _ in SURFACE_PARTS:
                writer.append(directory / name, import_outline=False)
            writer.write(merged)
            self.import_pdf(merged, date(2026, 3, 1))
        for name, (published, _) in DOCUMENTS.items():
            self.import_pdf(directory / name, published)

    def import_pdf(self, path, published):
        call_command(
            "import_knowledge_pdfs", path, published=published,
            classification=Classification.RESTRICTED, source=PDF_SOURCE,
        )
