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
    return _viewer(request, ImageKind.RADAR)


def satellite(request):
    return _viewer(request, ImageKind.SATELLITE)


def sat_report(request):
    """위성영상 분석 보고서(JSON): ?frame=영상 번호. 같은 시각 히마와리 적외 영상으로 계산한다 (imagery/sat_report.py)."""
    from django.http import JsonResponse

    from . import sat_report as rep
    from .models import ImageProduct

    profile = get_profile(request.user)
    frame = ImageProduct.objects.filter(pk=request.GET.get("frame") or 0, kind=ImageKind.SATELLITE,
                                        classification__lte=profile.clearance).first()
    if frame is None:
        return JsonResponse({"available": False, "errors": ["영상을 찾을 수 없습니다."]}, status=404)
    return JsonResponse(rep.report(frame.valid_time))
