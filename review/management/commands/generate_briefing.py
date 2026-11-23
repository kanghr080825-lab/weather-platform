"""정시 브리핑 초안 자동 생성 — 스케줄러(cron 등)에서 매 정시 실행."""
from django.core.management.base import BaseCommand

from review.services import build_briefing


class Command(BaseCommand):
    help = "정시 기상 브리핑 AI 초안을 생성합니다 (예보관 승인 대기 상태)."

    def handle(self, *args, **opts):
        draft = build_briefing()
        self.stdout.write(self.style.SUCCESS(f"초안 생성: {draft.title} (id={draft.pk})"))
