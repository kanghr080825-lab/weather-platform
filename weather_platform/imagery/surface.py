"""관측/실황 › 지상일기도: surface 폴더의 일기도 영상(surf_YYYYMMDDHH.png, UTC)을 시각별로 표출."""
import re
from datetime import datetime, timedelta, timezone as dt_tz
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

NAME_RE = re.compile(r"^surf_(\d{10})\.(?:png|jpe?g)$", re.I)
UTC = dt_tz.utc
KST = dt_tz(timedelta(hours=9))


def _dir():
    return Path(settings.PLATFORM.get("SURFACE_DATA_DIR") or "")


def charts():
    """{관측시각(UTC): 파일 경로} — 시각순. 폴더가 바뀌면 다음 요청에 바로 반영된다."""
    d = _dir()
    out = {}
    if d.is_dir():
        for p in d.iterdir():
            m = NAME_RE.match(p.name)
            if m and p.is_file():
                out[datetime.strptime(m[1], "%Y%m%d%H").replace(tzinfo=UTC)] = p
    return dict(sorted(out.items()))


def _label(t):
    return f"{t.astimezone(KST):%Y.%m.%d.%H}"


def surface(request):
    items = charts()
    times = list(items)
    cur = None
    if request.GET.get("t", "").isdigit() and len(request.GET["t"]) == 10:
        want = datetime.strptime(request.GET["t"], "%Y%m%d%H").replace(tzinfo=UTC)
        cur = want if want in items else None
    cur = cur or (times[-1] if times else None)
    i = times.index(cur) if cur else -1
    stamp = lambda t: f"{t:%Y%m%d%H}"
    return render(request, "imagery/surface.html", {
        "cur": cur, "cur_label": _label(cur) if cur else "", "cur_stamp": stamp(cur) if cur else "",
        "cur_utc": f"{cur:%H}UTC {cur:%d %b %Y}".upper() if cur else "",
        "prev": stamp(times[i - 1]) if i > 0 else "", "next": stamp(times[i + 1]) if 0 <= i < len(times) - 1 else "",
        "latest": stamp(times[-1]) if times else "", "is_latest": bool(times) and cur == times[-1],
        "options": [{"stamp": stamp(t), "label": _label(t) + " KST", "utc": f"{t:%d일 %H}UTC"} for t in times],
        "frames": [{"stamp": stamp(t), "label": _label(t), "url": f"img/{stamp(t)}.png"} for t in times],
        "count": len(times),
    })


@require_GET
def surface_image(request, stamp):
    if not re.fullmatch(r"\d{10}", stamp):
        raise Http404
    t = datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=UTC)
    path = charts().get(t)
    if path is None:
        raise Http404
    resp = HttpResponse(path.read_bytes(), content_type="image/png")  # 파일 핸들을 열어 두지 않는다(Windows)
    resp["Cache-Control"] = "private, max-age=3600"
    return resp
