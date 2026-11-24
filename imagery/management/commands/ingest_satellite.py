"""기상위성 원자료 폴더를 기상위성 영상(ImageProduct)으로 적재한다.

파일명 규칙 (GK2A AMI): gk2a_ami_le1b_<밴드>_<영역>_<UTC 시각 yyyymmddhhmm>.srv.png
- 파일명의 시각은 UTC 이므로 valid_time 에 UTC 로 넣는다 (ImageProduct 는 UTC 기준).
- 내용이 같은 파일(예: 'xxx.srv (1).png')은 SHA-256 으로 찾아 한 번만 넣는다.
- 같은 산출물·같은 시각이 이미 있으면 건너뛴다. 다시 실행해도 중복되지 않는다.

사용: python manage.py ingest_satellite <폴더경로>
"""
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from imagery.models import ImageKind, ImageProduct

SOURCE = "천리안2A(SAT_data)"
PRODUCT_NAMES = {"rgb-s-true": "천연색 RGB(GK2A AMI)"}
NAME_RE = re.compile(r"^gk2a_ami_le1b_(?P<band>[a-z0-9-]+)_[a-z0-9]+_(?P<ts>\d{12})\.srv(?: \(\d+\))?\.png$",
                     re.IGNORECASE)


def parse_name(name: str) -> tuple[str, datetime] | None:
    """파일명에서 (밴드, UTC 관측시각)을 뽑는다. 규칙에 맞지 않으면 None."""
    m = NAME_RE.match(name)
    if not m:
        return None
    valid_time = datetime.strptime(m.group("ts"), "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
    return m.group("band").lower(), valid_time


def product_name(band: str) -> str:
    """밴드 이름을 화면에 보일 산출물 이름으로 바꾼다."""
    return PRODUCT_NAMES.get(band, f"GK2A AMI {band}")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Command(BaseCommand):
    help = "기상위성 원자료 폴더(GK2A 파일명 규칙)를 기상위성 영상으로 적재합니다."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, path, **opts):
        folder = Path(path)
        if not folder.is_dir():
            raise CommandError(f"폴더가 없습니다: {folder}")
        created = skipped = 0
        seen_digests = set()
        for file in sorted(folder.glob("*.png")):
            parsed = parse_name(file.name)
            digest = _sha256(file) if parsed else None
            if parsed is None or digest in seen_digests:
                skipped += 1
                continue
            seen_digests.add(digest)
            band, valid_time = parsed
            product = product_name(band)
            if ImageProduct.objects.filter(kind=ImageKind.SATELLITE, product=product, valid_time=valid_time).exists():
                skipped += 1
                continue
            img = ImageProduct(kind=ImageKind.SATELLITE, product=product, valid_time=valid_time, source=SOURCE)
            with file.open("rb") as fh:
                img.image.save(f"gk2a_{valid_time:%Y%m%d%H%M}.png", File(fh), save=False)
            img.save()
            created += 1
        self.stdout.write(self.style.SUCCESS(f"기상위성 영상 {created}건 적재, {skipped}건 건너뜀 ({folder})"))
