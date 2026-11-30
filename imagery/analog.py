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
    "2024052721": {
        "summary": "한반도 주변에 고기압 중심이 분포하고, 일본 남쪽 해상에 저기압이 보입니다.",
        "features": (
            ("고·저기압", "한반도 북쪽과 중국 동부에 고기압 기호가 있으며, 일본 남쪽 해상에는 998 hPa 저기압 중심이 표시됩니다."),
            ("등압선", "한반도 주변의 등압선보다 일본 남쪽 저기압 주변의 등압선이 촘촘합니다."),
            ("전선", "한반도 부근에는 전선 기호가 뚜렷하게 보이지 않습니다."),
        ),
    },
    "2026030100": {
        "summary": "한반도 북서쪽에 고기압, 일본 북동쪽 해상에 뚜렷한 저기압이 있습니다.",
        "features": (
            ("고·저기압", "몽골 부근에 1045 hPa 고기압, 일본 북동쪽 해상에 983 hPa 저기압 중심이 표시됩니다."),
            ("등압선", "일본 북동쪽 저기압 주변에 닫힌 등압선이 모여 있으며, 한반도 부근의 등압선은 상대적으로 성깁니다."),
            ("전선", "한반도 부근에는 전선 기호가 뚜렷하게 보이지 않습니다."),
        ),
    },
    "2026111921": {
        "summary": "한반도 서쪽의 기압이 동쪽보다 높습니다.",
        "features": (
            ("고·저기압", "중국 내륙에는 1040 hPa를 넘는 고기압 중심이 있고, 일본 북동쪽 해상에는 980 hPa 안팎의 등압선이 보입니다."),
            ("등압선", "동해 북부와 일본 북쪽에서 등압선이 상대적으로 촘촘해, 한반도 서쪽보다 수평 기압 변화가 큽니다."),
            ("전선", "한반도 부근에는 전선 기호가 뚜렷하게 보이지 않습니다."),
        ),
    },
    "2026111918": {
        "summary": "한반도 서쪽에는 높은 기압, 일본 북쪽과 북동쪽에는 낮은 기압이 나타납니다.",
        "features": (
            ("고·저기압", "중국 내륙에 1040 hPa를 넘는 고기압 중심이 있고, 일본 북동쪽 해상에는 980 hPa 안팎의 등압선이 보입니다."),
            ("등압선", "한반도 부근에서는 서쪽에서 동쪽으로 기압이 낮아지며, 일본 북쪽에서 등압선이 더 촘촘합니다."),
            ("전선", "한반도 부근에는 전선 기호가 뚜렷하게 보이지 않습니다."),
        ),
    },
}


def chart_analysis(stamp):
    if stamp in CHART_ANALYSES:
        return {**CHART_ANALYSES[stamp], "method": "기상청 지상일기도 판독"}
    path = Path(__file__).with_name("chart_pressure_markings.json")
    if not stamp or not path.is_file():
        return None
    values = load_index(path, path.stat().st_mtime_ns).get(stamp)
    if not values:
        return None
    areas = ("한반도 서쪽", "한반도 동쪽", "동해 북부")
    highest = max(values)
    if highest - min(values) < 1:
        summary = "비교한 구역에서 파란 기압 표기의 밀도 차이가 작습니다."
    else:
        summary = f"{areas[values.index(highest)]}에서 파란 기압 표기가 가장 조밀합니다."
    return {
        "summary": summary,
        "features": tuple((area, f"파란 표기 면적 비율 {value:.1f}%") for area, value in zip(areas, values)),
        "method": "기상청 지상일기도 이미지 자동 분석",
        "limitation": "등압선과 기압 숫자를 함께 집계한 영상 지표입니다. 중심기압과 전선 위치는 원본에서 확인하세요.",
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
    chart_times = {stamp: chart_time(stamp) for stamp in sorted(available)}
    neighbors = index.get("neighbors", {})
    days = {}
    for stamp, timestamp in chart_times.items():
        if any(
            candidate in chart_times and abs(chart_times[candidate] - timestamp) > timedelta(hours=24)
            for candidate, _ in neighbors.get(stamp, ())
        ):
            days.setdefault(timestamp.date(), []).append(stamp)
    if not days:
        return render(request, "imagery/analog.html", {"no_matches": bool(available)})

    today = timezone.localdate(timezone=KST)
    default_day = min(days, key=lambda day: (abs(day - today), day > today))
    requested = request.GET.get("date")
    try:
        day = date.fromisoformat(requested) if requested else default_day
    except ValueError:
        day = default_day
    if day not in days:
        day = default_day
    options = days[day]
    stamp = request.GET.get("t")
    selected = stamp if stamp in options else (options[-1] if options else None)
    matches = []
    if selected:
        selected_time = chart_time(selected)
        for candidate, score in neighbors.get(selected, []):
            if candidate in available and abs(chart_time(candidate) - selected_time) > timedelta(hours=24):
                matches.append({**chart(candidate), "score": f"{score:.3f}"})
            if len(matches) == 5:
                break
    return render(request, "imagery/analog.html", {
        "day": day.isoformat(),
        "available_days": [value.isoformat() for value in days],
        "min_day": min(days).isoformat(), "max_day": max(days).isoformat(),
        "options": [chart(value) for value in options],
        "selected": chart(selected) if selected else None,
        "analysis": chart_analysis(selected),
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
