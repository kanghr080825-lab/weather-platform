"""공통 유틸: 프로필 조회, 감사 로그, 지리 계산, 플러그인 로딩."""
import math
from importlib import import_module

from django.conf import settings

from .models import AuditLog, Role, UserProfile


def get_profile(user):
    if not user or not user.is_authenticated:
        return None
    profile, _ = UserProfile.objects.get_or_create(
        user=user, defaults={"role": Role.ADMIN if user.is_superuser else Role.OPERATOR}
    )
    return profile


def client_ip(request):
    return request.META.get("REMOTE_ADDR") if request else None


def audit(request, action, target="", **detail):
    user = request.user if request and request.user.is_authenticated else None
    AuditLog.objects.create(user=user, action=action, target=str(target)[:200], detail=detail, ip=client_ip(request))


def load_plugin(dotted_path, *args, **kwargs):
    """설정 문자열('pkg.module.Class')로 교체 가능한 구성요소를 생성한다."""
    module_path, _, name = dotted_path.rpartition(".")
    return getattr(import_module(module_path), name)(*args, **kwargs)


def platform_setting(key):
    return settings.PLATFORM[key]


# ---- 지리 계산 ----
EARTH_KM = 6371.0
DIR8 = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"]


def distance_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def dir8(deg):
    return DIR8[int(((deg % 360) + 22.5) // 45) % 8]


def nearest_station(lat, lon, stations):
    best = None
    for s in stations:
        d = distance_km(lat, lon, s.lat, s.lon)
        if best is None or d < best[1]:
            best = (s, d)
    return best
