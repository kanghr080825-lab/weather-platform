from time import sleep
from urllib.error import HTTPError, URLError

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max

from core.models import Classification
from knowledge import rag
from knowledge.models import DataType, IndexEntry


class Command(BaseCommand):
    help = "Build embeddings for searchable regulation and document chunks."

    def embed_batch(self, texts):
        for attempt in range(4):
            try:
                return rag.embed(texts)
            except (URLError, TimeoutError) as error:
                if isinstance(error, HTTPError) and error.code not in {408, 429, 500, 502, 503, 504}:
                    raise
                if attempt == 3:
                    raise
                delay = 2 ** (attempt + 1)
                self.stderr.write(f"Embedding request failed temporarily. Retrying in {delay}s.")
                sleep(delay)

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
            vectors = self.embed_batch([f"{row.title}\n{row.text}" for row in batch])
            for row, vector in zip(batch, vectors, strict=True):
                row.embedding = {"model": rag.embedding_model(), "vector": vector}
            IndexEntry.objects.bulk_update(batch, ["embedding"])
            cursor = batch[-1].pk
            count += len(batch)
            if count % 320 == 0:
                self.stdout.write(f"Embedding progress: {count} chunks.")
        self.stdout.write(self.style.SUCCESS(f"{count} document chunks embedded"))
