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
