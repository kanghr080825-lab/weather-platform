"""인터넷 조회가 안 될 때 보여 줄 저장 영상을 만든다(저장소에 넣어 두는 파일).

- 위성: 흑백 적외 영상 6장(10분 간격) → imagery/sample_data/sat_ir/ir_<UTC yyyymmddHHMM>.png
- 레이더(시연 집중호우): 최신부터 2시간 전까지 13장 → imagery/sample_data/radar_demo/k00.png … k12.png
  (시연 강수는 '몇 분 전 프레임인가'로만 정해지므로, 언제 만들어도 같은 그림이다)

사용: python manage.py save_imagery_samples --sat-end 2026-12-01T05:50 [--count 6]
"""
from datetime import datetime
from datetime import timezone as dt_timezone

from django.core.management.base import BaseCommand

from imagery import radar_live, sat_ir


class Command(BaseCommand):
    help = "저장 영상(위성 흑백 적외·시연 레이더)을 imagery/sample_data 에 만듭니다."

    def add_arguments(self, parser):
        parser.add_argument("--sat-end", help="위성 마지막 영상 시각(UTC, 예: 2026-12-01T05:50). 없으면 위성은 건너뜀")
        parser.add_argument("--count", type=int, default=sat_ir.COUNT)
        parser.add_argument("--no-radar", action="store_true")

    def handle(self, *args, **opts):
        if opts["sat_end"]:
            end = datetime.strptime(opts["sat_end"], "%Y-%m-%dT%H:%M").replace(tzinfo=dt_timezone.utc)
            end_ts = sat_ir.to_ts(end) // 600 * 600
            sat_ir.STORE_DIR.mkdir(parents=True, exist_ok=True)
            for old in sat_ir.STORE_DIR.glob("ir_*.png"):
                old.unlink()
            for k in range(opts["count"] - 1, -1, -1):
                ts = end_ts - 600 * k
                png = sat_ir.render(ts)
                path = sat_ir._stored_path(ts)
                path.write_bytes(png)
                self.stdout.write(f"위성 {sat_ir.label(ts)} KST → {path.name} ({len(png) // 1024}KB)")
        if not opts["no_radar"]:
            radar_live.DEMO_STORE.mkdir(parents=True, exist_ok=True)
            latest = max(f["ts"] for f in radar_live._demo_frames())
            for k in range(radar_live.DEMO_FRAMES):
                png = radar_live.render_demo_png({"ts": latest - 600 * k, "demo": True})
                path = radar_live.DEMO_STORE / f"k{k:02d}.png"
                path.write_bytes(png)
                self.stdout.write(f"레이더 {k * 10}분 전 → {path.name} ({len(png) // 1024}KB)")
