from django.core.management.base import BaseCommand

from core.gts import seed_gts


class Command(BaseCommand):
    help = "북한 GTS 지점과 시연용 관측·예보를 기존 데이터에 추가합니다(기존 시연 데이터의 최신 관측 시각 기준)."

    def handle(self, *args, **opts):
        n, o, p = seed_gts()
        self.stdout.write(self.style.SUCCESS(f"북한 GTS 지점 {n}개 · 관측 {o}건 · 예보 {p}건 생성"))
