from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max

from core.models import Classification
from knowledge import rag
from knowledge.models import DataType, IndexEntry


class Command(BaseCommand):
    help = "Build embeddings for searchable regulation and document chunks."

    def handle(self, *args, **options):
        if not rag.enabled():
            raise CommandError("Configure the selected knowledge AI provider first.")
        rows = IndexEntry.objects.filter(
            source_model="knowledge.Document", data_type=DataType.DOC, blocked=False,
        )
        if rag.uses_document_allowlist():
            rows = rows.filter(
                source_id__in=rag.allowed_documents(max(Classification.values)).values("pk"),
            )
        last = rows.aggregate(last=Max("pk"))["last"] or 0
        cursor = count = 0
        while cursor < last:
            batch = list(rows.filter(pk__gt=cursor, pk__lte=last).order_by("pk")[:32])
            if not batch:
                break
            vectors = rag.embed([f"{row.title}\n{row.text}" for row in batch])
            for row, vector in zip(batch, vectors, strict=True):
                row.embedding = {"model": rag.embedding_model(), "vector": vector}
            IndexEntry.objects.bulk_update(batch, ["embedding"])
            cursor = batch[-1].pk
            count += len(batch)
        self.stdout.write(self.style.SUCCESS(f"{count} document chunks embedded"))
