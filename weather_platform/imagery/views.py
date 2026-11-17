from datetime import date, datetime, time

from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from core.utils import get_profile

from . import received
from . import synthetic as syn
from .models import ImageKind, ImageProduct
from .services import latest_frames


def _viewer(request, kind):
    profile = get_profile(request.user)
    frames = latest_frames(kind, count=int(request.GET.get("count") or 6), clearance=profile.clearance)
    current = frames[-1] if frames else None
    return render(request, "imagery/viewer.html", {
        "kind": ImageKind(kind), "frames": frames, "current": current,
        "detections": list(current.detections.all()) if current else [],
    })


def radar(request):
    return _viewer(request, ImageKind.RADAR)


COUNTS = [6, 9, 13, 18, 24]
SPEEDS = ["0.25", "0.50", "1.00", "2.00"]


def _choice(value, options, default):
    return value if value in options else default


def satellite(request):
    """기상위성: 위성·지역·영상 선택 + 시각 범위 조회 + 영상 동화(애니메이션).

    GK-2A 의 해당 지역·영상이 SAT_data 폴더에 있으면 수신 영상을, 없으면 시연용 합성 영상을 쓴다.
    처음 열 때(선택값 없음)는 수신 영상이 있는 조합을 기본으로 보여 준다.
    """
    q = request.GET
    real = received.available()
    default_area, default_product = ("ea", "true") if ("ea", "true") in real else next(iter(real), ("kp", "rgb"))
    sat = _choice(q.get("sat"), syn.SATELLITES, "gk2a")
    area = _choice(q.get("area"), syn.AREAS, default_area)
    product = _choice(q.get("product"), syn.PRODUCTS, default_product)
    use_real = sat == "gk2a" and (area, product) in real
    count = int(_choice(q.get("count"), [str(c) for c in COUNTS], "18" if use_real else "13"))
    speed = _choice(q.get("speed"), SPEEDS, "0.50")
    coast = q.get("coast", "1") == "1"
    grid = q.get("grid") == "1"

    end = None
    try:
        d = date.fromisoformat(q.get("date", ""))
        h = int(q.get("hour", ""))
        if 0 <= h <= 23:
            end = datetime.combine(d, time(h, 59), tzinfo=syn.KST).astimezone(syn.UTC)
    except ValueError:
        pass

    gaps = []
    if use_real:
        all_times = list(received.index()[(area, product)])
        latest = all_times[-1]
        times = received.frame_times(area, product, end or latest, count)
        if not times:  # 선택 시각 이전 수신 영상 없음 → 합성 영상
            use_real = False
        else:
            gaps = received.missing_slots(times)
    if not use_real:
        latest = syn.latest_time(sat)
        times = syn.frame_times(sat, end or latest, count)

    def url(t):
        stamp = f"{t:%Y%m%d%H%M}"
        if use_real:
            return reverse("imagery:satellite_received", args=[area, product, stamp])
        return (reverse("imagery:satellite_frame", args=[sat, area, product, stamp])
                + f"?coast={int(coast)}&grid={int(grid)}")

    frames = [{
        "url": url(t),
        "kst": f"{t.astimezone(syn.KST):%H:%M}", "kst_full": f"{t.astimezone(syn.KST):%Y/%m/%d %H:%M}",
        "day": f"{t.astimezone(syn.KST):%m/%d}", "title": syn.frame_title(sat, product, t),
    } for t in times]
    last_kst = times[-1].astimezone(syn.KST)

    profile = get_profile(request.user)
    caption = (ImageProduct.objects.filter(kind=ImageKind.SATELLITE, classification__lte=profile.clearance)
               .exclude(caption="").first())
    width, height = received.image_size(area, product) if use_real else syn.image_size(area)
    return render(request, "imagery/satellite.html", {
        "sat": sat, "area": area, "product": product, "count": count, "speed": speed, "coast": coast, "grid": grid,
        "satellites": syn.SATELLITES, "areas": syn.AREAS, "products": syn.PRODUCTS,
        "counts": COUNTS, "speeds": SPEEDS, "hours": range(24),
        "sel_date": f"{last_kst:%Y-%m-%d}", "sel_hour": last_kst.hour,
        "frames": frames, "img_w": width, "img_h": height,
        "is_latest": times[-1] == latest, "caption": caption,
        "interval_note": "통과 시각별" if sat == "polar" else f"{syn.SATELLITES[sat]['interval']}분 간격",
        "use_real": use_real, "gaps": [f"{g.astimezone(syn.KST):%H:%M}" for g in gaps],
        "real_areas": {a for a, _ in real}, "real_products": {p for a, p in real if a == area},
        "real_total": len(received.index().get((area, product), {})) if use_real else 0,
    })


@require_GET
def satellite_received(request, area, product, stamp):
    """SAT_data 수신 영상(축소 JPEG). 색인에 있는 파일만 내보낸다."""
    try:
        t = datetime.strptime(stamp, "%Y%m%d%H%M").replace(tzinfo=syn.UTC)
    except ValueError:
        raise Http404
    path = received.file_for(area, product, t)
    if path is None or not path.is_file():
        raise Http404
    resp = HttpResponse(received.render(path), content_type="image/jpeg")
    resp["Cache-Control"] = "private, max-age=86400"
    return resp


@require_GET
def satellite_frame(request, sat, area, product, stamp):
    if sat not in syn.SATELLITES or area not in syn.AREAS or product not in syn.PRODUCTS:
        raise Http404
    try:
        datetime.strptime(stamp, "%Y%m%d%H%M")
    except ValueError:
        raise Http404
    body = syn.render_frame(sat, area, product, stamp, request.GET.get("coast", "1") == "1",
                            request.GET.get("grid") == "1")
    resp = HttpResponse(body, content_type="image/jpeg")
    resp["Cache-Control"] = "private, max-age=86400"
    return resp
