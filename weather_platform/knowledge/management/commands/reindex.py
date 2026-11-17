from django.core.management.base import BaseCommand

from knowledge.indexer import reindex_all


class Command(BaseCommand):
    help = "문서·영상 캡션·예보문 검색 색인을 다시 만듭니다."

    def handle(self, *args, **opts):
        self.stdout.write(self.style.SUCCESS(f"색인 {reindex_all()}건"))
