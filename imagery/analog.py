import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone as dt_timezone
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from . import analog_drive

UTC = dt_timezone.utc
KST = dt_timezone(timedelta(hours=9))


STAMP = re.compile(r"(?:kim_)?sfc3_anlden_pa4_(\d{10})\.(gif|png|jpe?g)$", re.I)
MIME = {"gif": "image/gif", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}
logger = logging.getLogger(__name__)


def original_root():
    default = settings.BASE_DIR.parent / "[원본]" / "기상청_3시간_지상일기도"
    return Path(os.environ.get("ANALOG_ORIGINAL_DIR", default))


@lru_cache(maxsize=1)
def originals(root):
    result = {}
    for path in sorted(root.rglob("*")):
        match = STAMP.fullmatch(path.name)
        if match and path.is_file():
            result[match[1]] = (path, None, MIME[match[2].lower()])
    for path in sorted(root.rglob("*.zip")):
        with ZipFile(path) as archive:
            for name in archive.namelist():
                match = STAMP.fullmatch(Path(name).name)
                if match:
                    result.setdefault(match[1], (path, name, MIME[match[2].lower()]))
    return result


@lru_cache(maxsize=2)
def load_index(path, modified):
    return json.loads(path.read_text(encoding="utf-8"))


def chart_index():
    default = settings.BASE_DIR.parent / ".analog-preview" / "index.json"
    path = Path(os.environ.get("ANALOG_INDEX_PATH", default))
    try:
        modified = path.stat().st_mtime_ns
    except FileNotFoundError:
        return {}
    return load_index(path, modified)


def chart_time(stamp):
    return datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=UTC).astimezone(KST)


CHART_ANALYSES = {
    "2026111921": {
        "summary": "한반도 서쪽의 기압이 동쪽보다 높습니다.",
        "features": (
            ("고·저기압", "중국 내륙에는 1040 hPa를 넘는 고기압 중심이 있고, 일본 북동쪽 해상에는 980 hPa 안팎의 등압선이 보입니다."),
            ("등압선", "동해 북부와 일본 북쪽에서 등압선이 상대적으로 촘촘해, 한반도 서쪽보다 수평 기압 변화가 큽니다."),
            ("전선", "한반도 부근에는 전선 기호가 뚜렷하게 보이지 않습니다."),
        ),
    },
}


def chart(stamp):
    time = chart_time(stamp)
    return {"stamp": stamp, "label": time.strftime("%Y.%m.%d %H:%M"), "hour": time.strftime("%H:%M")}


@require_safe
def page(request):
    try:
        if analog_drive.configured():
            available, index = analog_drive.catalog()
        else:
            available, index = originals(original_root()), chart_index()
    except analog_drive.DriveError:
        logger.exception("Could not load the analog chart catalog")
        return render(request, "imagery/analog.html", {"source_unavailable": True}, status=503)
    times = sorted(available)
    days = {}
    for stamp in times:
        days.setdefault(chart_time(stamp).date(), []).append(stamp)
    if not days:
        return render(request, "imagery/analog.html")

    today = timezone.localdate(timezone=KST)
    default_day = min(days, key=lambda day: (abs(day - today), day > today))
    requested = request.GET.get("date")
    try:
        day = date.fromisoformat(requested) if requested else default_day
    except ValueError:
        day = default_day
    options = days.get(day, [])
    stamp = request.GET.get("t")
    selected = stamp if stamp in options else (options[-1] if options else None)
    matches = []
    if selected:
        selected_time = chart_time(selected)
        for candidate, score in index.get("neighbors", {}).get(selected, []):
            if candidate in available and abs(chart_time(candidate) - selected_time) > timedelta(hours=24):
                matches.append({**chart(candidate), "score": f"{score:.3f}"})
            if len(matches) == 5:
                break
    return render(request, "imagery/analog.html", {
        "day": day.isoformat(),
        "min_day": min(days).isoformat(), "max_day": max(days).isoformat(),
        "options": [chart(value) for value in options],
        "selected": chart(selected) if selected else None,
        "analysis": CHART_ANALYSES.get(selected),
        "matches": matches, "method": index.get("method", ""),
    })


@require_safe
def image(request, stamp):
    if analog_drive.configured():
        try:
            available, _ = analog_drive.catalog()
            if stamp not in available:
                raise Http404
            return chart_image(analog_drive.read_original(stamp), "image/gif")
        except analog_drive.DriveError:
            logger.exception("Could not load an original analog chart")
            return HttpResponse(status=503)

    item = originals(original_root()).get(stamp)
    if not item:
        raise Http404
    path, member, mime = item
    if member:
        with ZipFile(path) as archive:
            payload = archive.read(member)
    else:
        payload = path.read_bytes()
    return chart_image(payload, mime)


def chart_image(payload, mime):
    response = HttpResponse(payload, content_type=mime)
    response["Cache-Control"] = "private, max-age=3600"
    return response
