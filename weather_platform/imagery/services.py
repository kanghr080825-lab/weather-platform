"""레이더 강수·뇌우 영역 탐지 플러그인 (FR-10, 설계서 5.2 기상 전문 분석모델).

초안은 반사도 임계값 + 연결요소 분석. 운영 시 같은 인터페이스(detect)를 가진
YOLO 계열 객체탐지 모델로 교체한다 (settings.PLATFORM['DETECTOR']).
"""
import math
from collections import deque
from datetime import timedelta

import numpy as np
from PIL import Image

from core.models import Station
from core.utils import bearing_deg, dir8, distance_km, load_plugin, nearest_station, platform_setting

from .models import Detection, ImageKind, ImageProduct

KM_PER_DEG_LAT = 111.0


class ThresholdDetector:
    name = "threshold-v0"
    rain_dbz = 20
    storm_dbz = 45
    min_cells = 6

    def detect(self, product):
        """[(label, max_dbz, lat, lon, area_km2), ...]"""
        if not product.data_file:
            return []
        with product.data_file.open("rb") as fh:
            grid = np.asarray(Image.open(fh).convert("L"), dtype=np.float32) / 3.0  # 0~85 dBZ
        h, w = grid.shape
        step = 2
        g = grid[::step, ::step]
        mask = g >= self.rain_dbz
        seen = np.zeros_like(mask)
        dlat = (product.north - product.south) / h * step
        dlon = (product.east - product.west) / w * step
        out = []
        for y0, x0 in zip(*np.nonzero(mask)):
            if seen[y0, x0]:
                continue
            cells, q = [], deque([(y0, x0)])
            seen[y0, x0] = True
            while q:
                y, x = q.popleft()
                cells.append((y, x))
                for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                    if 0 <= ny < g.shape[0] and 0 <= nx < g.shape[1] and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            if len(cells) < self.min_cells:
                continue
            ys, xs = np.array(cells).T
            lat = product.north - (ys.mean() + 0.5) * dlat
            lon = product.west + (xs.mean() + 0.5) * dlon
            cell_km2 = (dlat * KM_PER_DEG_LAT) * (dlon * KM_PER_DEG_LAT * math.cos(math.radians(lat)))
            vmax = float(g[ys, xs].max())
            label = "뇌우역(대류셀)" if vmax >= self.storm_dbz else "강수역"
            out.append((label, round(vmax), round(lat, 3), round(lon, 3), round(len(cells) * cell_km2)))
        return out


def analyze_radar(product, previous=None):
    """탐지 → 이동벡터 → 캡션 생성 후 저장. 캡션은 문서 색인(RAG) 대상이 된다."""
    detector = load_plugin(platform_setting("DETECTOR"))
    product.detections.all().delete()
    prev = list(previous.detections.all()) if previous else []
    minutes = (product.valid_time - previous.valid_time).total_seconds() / 60 if previous else 0
    stations = list(Station.objects.filter(is_airbase=True))
    lines = []
    for label, vmax, lat, lon, area in detector.detect(product):
        motion_dir = motion_kt = None
        if prev and minutes > 0:
            near = min(prev, key=lambda d: distance_km(lat, lon, d.lat, d.lon))
            dist = distance_km(near.lat, near.lon, lat, lon)
            if 0.5 < dist < 60:
                motion_dir = round(bearing_deg(near.lat, near.lon, lat, lon))
                motion_kt = round(dist / (minutes / 60) / 1.852)
        Detection.objects.create(image=product, label=label, max_value=vmax, lat=lat, lon=lon, area_km2=area,
                                 motion_dir=motion_dir, motion_kt=motion_kt, model_name=detector.name)
        ref = nearest_station(lat, lon, stations)
        where = ""
        if ref:
            st, d = ref
            where = f"{st.name} {dir8(bearing_deg(st.lat, st.lon, lat, lon))}쪽 약 {d:.0f}km 부근"
        move = f", {dir8(motion_dir)}쪽으로 {motion_kt}kt 이동" if motion_dir is not None else ""
        lines.append(f"{where} {label}(최대 {vmax}dBZ, 면적 약 {area}km²){move}")
    product.caption = ("탐지된 강수역 없음" if not lines else " / ".join(lines))
    product.save(update_fields=["caption"])
    return product.caption


def latest_frames(kind, count=6, clearance=0):
    qs = ImageProduct.objects.filter(kind=kind, classification__lte=clearance)
    latest = qs.first()
    if not latest:
        return []
    since = latest.valid_time - timedelta(minutes=10 * (count - 1) + 1)
    return list(qs.filter(valid_time__gte=since, product=latest.product).order_by("valid_time"))


__all__ = ["ThresholdDetector", "analyze_radar", "latest_frames", "ImageKind"]
