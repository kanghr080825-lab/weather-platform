"""기상전망 PPT → 슬라이드 이미지·PDF 변환과 저장.

변환기는 이 PC 에 설치된 PowerPoint 를 자동화(COM)해서 쓴다(추가 패키지 불필요).
PowerPoint 가 없는 서버에서는 변환이 실패하므로, 그때는 PDF 를 함께 올려 'PDF만 제공' 으로 표출한다.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.core.files import File
from django.core.files.base import ContentFile

from .models import ConvertStatus, Outlook, Slide

SCRIPT = Path(__file__).with_name("convert_pptx.ps1")
MAX_BYTES = 80 * 1024 * 1024
TIMEOUT_SEC = 240


class ConvertError(Exception):
    pass


def convert_pptx(src, out_dir, width=1600):
    """src(.pptx) → out_dir 에 slide-NNN.png, deck.pdf, slides.json. [(쪽, 제목, PNG 경로)], PDF 경로(없으면 None)."""
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        raise ConvertError("PowerShell 을 찾을 수 없습니다(Windows + PowerPoint 환경에서만 자동 변환).")
    try:
        proc = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
             "-Src", str(src), "-OutDir", str(out_dir), "-Width", str(width)],
            capture_output=True, timeout=TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        raise ConvertError(f"변환 시간이 {TIMEOUT_SEC}초를 넘었습니다.")
    out = (proc.stdout or b"").decode("utf-8", "replace") + (proc.stderr or b"").decode("utf-8", "replace")
    meta = Path(out_dir) / "slides.json"
    if proc.returncode != 0 or not meta.is_file():
        raise ConvertError("PowerPoint 변환 실패: " + (out.strip()[-600:] or f"종료 코드 {proc.returncode}"))
    slides = []
    for row in json.loads(meta.read_text(encoding="utf-8")):
        png = Path(out_dir) / f"slide-{int(row['number']):03d}.png"
        if png.is_file():
            slides.append((int(row["number"]), row.get("title") or "", png))
    if not slides:
        raise ConvertError("슬라이드를 한 장도 만들지 못했습니다.")
    pdf = Path(out_dir) / "deck.pdf"
    return slides, (pdf if pdf.is_file() else None)


def validate_upload(f, exts):
    name = (getattr(f, "name", "") or "").lower()
    if not name.endswith(tuple(exts)):
        return f"{' / '.join(exts)} 파일만 올릴 수 있습니다."
    if getattr(f, "size", 0) > MAX_BYTES:
        return f"파일이 너무 큽니다(최대 {MAX_BYTES // 1024 // 1024}MB)."
    return ""


def create_outlook(*, title, period, issued, pptx, pdf=None, author="", contact="", user=None, converter=None):
    """자료를 저장하고 슬라이드로 변환한다. 변환에 실패해도 원본은 보존하고 상태에 남긴다."""
    outlook = Outlook(title=title, period=period, issued=issued, author=author, contact=contact, uploaded_by=user)
    outlook.pptx.save(Path(pptx.name).name, pptx, save=False)
    if pdf:
        outlook.pdf.save(Path(pdf.name).name, pdf, save=False)
    outlook.save()
    rebuild_slides(outlook, converter=converter)
    return outlook


def rebuild_slides(outlook, converter=None):
    converter = converter or convert_pptx
    outlook.slides.all().delete()
    with tempfile.TemporaryDirectory(prefix="outlook_") as tmp:
        try:
            slides, pdf = converter(outlook.pptx.path, tmp)
        except ConvertError as exc:
            outlook.status = ConvertStatus.PDF_ONLY if outlook.pdf else ConvertStatus.FAILED
            outlook.convert_log = str(exc)
            outlook.save(update_fields=["status", "convert_log"])
            return outlook
        for number, title, png in slides:
            slide = Slide(outlook=outlook, number=number, title=title[:200])
            slide.image.save(f"o{outlook.pk}_s{number:03d}.png", ContentFile(png.read_bytes()), save=False)
            slide.save()
        if pdf and not outlook.pdf:
            with open(pdf, "rb") as fh:
                outlook.pdf.save(Path(outlook.pptx.name).stem + ".pdf", File(fh), save=False)
    outlook.status = ConvertStatus.READY
    outlook.convert_log = f"슬라이드 {len(slides)}장 변환"
    outlook.save()
    return outlook
