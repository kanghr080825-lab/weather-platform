from django.core.management.base import BaseCommand, CommandError

from knowledge import rag


class Command(BaseCommand):
    help = "Verify embedding and answer generation with a public example."

    def handle(self, *args, **options):
        if not rag.enabled():
            raise CommandError("Configure the selected knowledge AI provider first.")
        try:
            vectors = rag.embed(["물은 표준 대기압에서 섭씨 100도에 끓습니다."])
            answer = rag.answer("한국어로 짧게 인사하세요.", [])
        except (OSError, IndexError, KeyError, ValueError) as exc:
            raise CommandError(f"AI smoke test failed ({type(exc).__name__}).") from None
        if len(vectors) != 1 or not vectors[0] or not answer or not answer.strip():
            raise CommandError("AI smoke test returned an empty result.")
        self.stdout.write(f"AI smoke test passed ({len(vectors[0])} embedding dimensions).")
