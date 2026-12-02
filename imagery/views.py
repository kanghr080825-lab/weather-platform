from django.shortcuts import render

from core.utils import get_profile

from .models import ImageKind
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
    """레이다: 인터넷 합성 레이더(RainViewer) 최근 2시간 영상 + 분석 보고서. 조회가 안 되면 저장된 시연 영상."""
    from django.conf import settings
    from django.templatetags.static import static
    from django.urls import reverse

    from . import radar_live

    try:
        fl = radar_live.frames() if radar_live.available() else []
    except Exception:  # noqa: BLE001 — 인터넷 조회 실패 시 저장해 둔 시연 영상으로 대신한다
        fl = []
    demo = radar_live.demo()
    fallback = not fl
    if fallback:                          # 인터넷 레이더가 비면 저장 영상(시연 집중호우)을 보여 준다
        fl, demo = radar_live._demo_frames(), True
    for f in fl:
        f["url"] = reverse("imagery:radar_frame", args=[f["ts"]]) + ("?fb=1" if fallback else "")
    return render(request, "imagery/radar.html", {
        "frames": fl, "bbox": list(radar_live.BBOX),
        "provinces_url": static("data/kostat_provinces_2013.json"), "north_url": static("data/ne_korea_north.json"),
        "live": settings.PLATFORM.get("LIVE_WEATHER", True), "demo": demo, **_kma_context(),
    })


def _kma_context():
    """시연 레이더를 기상청 실황 레이더 모양으로 그릴 자료: 강수강도 색표(위가 강한 비)·관측소 반경."""
    from core import demo_severe

    return {"kma_scale": [{"lo": lo, "color": c} for lo, c in reversed(demo_severe.KMA_SCALE)],
            "kma_sites": {"range_km": demo_severe.RADAR_RANGE_KM, "sites": [[x, y] for _, x, y in demo_severe.RADAR_SITES]}}


def radar_frame(request, ts):
    """레이더 프레임 PNG (경위도 격자, 투명 바탕)."""
    from django.http import Http404, HttpResponse

    from . import radar_live

    if radar_live.demo() or request.GET.get("fb"):   # 시연·저장 영상: 목록에서 빠진 시각도 가까운 프레임으로
        frame = radar_live.demo_frame(ts)
    else:
        try:
            frame = radar_live._frame(ts) if radar_live.available() else None
        except Exception:  # noqa: BLE001
            frame = None
    if frame is None:
        raise Http404
    try:
        png = radar_live.frame_png(frame)
    except Exception:  # noqa: BLE001
        raise Http404 from None
    response = HttpResponse(png, content_type="image/png")
    response["Cache-Control"] = "max-age=3600"
    return response


def radar_report(request):
    """레이다영상 분석 보고서(JSON): ?ts=프레임 시각(유닉스 초)."""
    from django.http import JsonResponse

    from . import radar_live

    try:
        ts = int(request.GET.get("ts") or 0)
    except ValueError:
        ts = 0
    return JsonResponse(radar_live.report(ts))


def satellite(request):
    """위성: 흑백 적외 영상(히마와리-9 Band 13) 최근 1시간 + 분석 보고서. 인터넷이 안 되면 저장 영상(지난 영상)."""
    from django.templatetags.static import static
    from django.urls import reverse

    from . import sat_ir

    fl, live = sat_ir.frames()
    if not fl:
        return _viewer(request, ImageKind.SATELLITE)
    for f in fl:
        f["url"] = reverse("imagery:sat_frame", args=[f["ts"]])
    return render(request, "imagery/satellite.html", {
        "frames": fl, "bbox": list(sat_ir.BBOX), "live": live, "source": sat_ir.SOURCE,
        "provinces_url": static("data/kostat_provinces_2013.json"), "north_url": static("data/ne_korea_north.json"),
        "coast_url": static("data/east_asia_coast.json"),
    })


def sat_frame(request, ts):
    """흑백 적외 프레임 PNG (경위도 격자, 자료 없는 곳 투명)."""
    from django.http import Http404, HttpResponse

    from . import sat_ir

    try:
        png = sat_ir.png_for(int(ts))
    except Exception:  # noqa: BLE001
        raise Http404 from None
    response = HttpResponse(png, content_type="image/png")
    response["Cache-Control"] = "max-age=3600"
    return response


def sat_report(request):
    """위성영상 분석 보고서(JSON): ?ts=영상 시각(유닉스 초) 또는 ?frame=영상 번호. 같은 시각 히마와리 적외 영상으로 계산한다."""
    from datetime import datetime
    from datetime import timezone as dt_timezone

    from django.http import JsonResponse

    from . import sat_report as rep
    from .models import ImageProduct

    ts = request.GET.get("ts") or ""
    if ts.isdigit():
        return JsonResponse(rep.report(datetime.fromtimestamp(int(ts), dt_timezone.utc)))
    profile = get_profile(request.user)
    frame = ImageProduct.objects.filter(pk=request.GET.get("frame") or 0, kind=ImageKind.SATELLITE,
                                        classification__lte=profile.clearance).first()
    if frame is None:
        return JsonResponse({"available": False, "errors": ["영상을 찾을 수 없습니다."]}, status=404)
    return JsonResponse(rep.report(frame.valid_time))
