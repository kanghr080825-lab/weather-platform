"""GraphCast 예보 파일에서 필요한 변수·영역만 읽어 DB에 저장한다.

- 원천이 http(s)면 fsspec 으로 부분 읽기(전체 약 5.7GB 를 내려받지 않는다).
- source_path 를 주면 그 로컬 파일을 읽는다(테스트·수동 반입용).
"""

import math
from datetime import datetime, timezone as dt_timezone

import fsspec
import h5py
import numpy as np
from django.db import transaction
from django.utils import timezone

from core.models import Station

from . import source
from .models import GraphcastField, GraphcastRun, GraphcastStationSeries

REGION_LAT = (20.0, 50.0)  # 표출 영역: 중국 동부·한반도·일본 (북위 20~50도, 동경 100~150도)
REGION_LON = (100.0, 150.0)
STRIDE = 2  # 원천 0.25° 중 두 칸마다 1개 → 0.5° 격자 (영역이 넓어 저장량을 줄인다)
PAD = 1.0  # 경계 바깥 지점도 격자값을 잡을 수 있도록 여유
MAX_STATION_DISTANCE = 0.5  # 가장 가까운 격자가 이보다 멀면 그 지점은 건너뛴다(도)


def _open(src):
    if src.startswith(("http://", "https://")):
        import aiohttp

        return fsspec.open(
            src, "rb", block_size=2 << 20,
            client_kwargs={"timeout": aiohttp.ClientTimeout(total=1800)},
        )
    return open(src, "rb")


def _span(axis, lo, hi):
    idx = np.nonzero((axis >= lo) & (axis <= hi))[0]
    if idx.size == 0:
        raise ValueError(f"원천 격자에 {lo}~{hi} 구간이 없습니다")
    return int(idx.min()), int(idx.max()) + 1


def _values(arr, digits=1):
    """numpy 배열 -> JSON 에 넣을 수 있는 목록(NaN 은 None)."""
    return [None if not math.isfinite(x) else round(float(x), digits) for x in np.ravel(arr)]


def _extract(h):
    lat = h["latitude"][:]
    lon = h["longitude"][:]
    lat0, lat1 = _span(lat, REGION_LAT[0] - PAD, REGION_LAT[1] + PAD)
    lon0, lon1 = _span(lon, REGION_LON[0] - PAD, REGION_LON[1] + PAD)
    lat_sub, lon_sub = lat[lat0:lat1:STRIDE], lon[lon0:lon1:STRIDE]

    raw = {name: h[name][:, lat0:lat1:STRIDE, lon0:lon1:STRIDE].astype(np.float64) for name in source.SOURCE_VARS}
    fields = {
        "t2m_c": raw["t2"] - 273.15,
        "msl_hpa": raw["msl"] / 100.0,
        "wind_ms": np.hypot(raw["u10"], raw["v10"]),
        "precip_mm": np.clip(raw["apcp"] * 1000.0, 0.0, None),  # 6시간 누적 강수 (m -> mm), 모델의 음수 잔차는 0 으로
    }

    series = []
    for station in Station.objects.all():
        iy = int(np.argmin(np.abs(lat_sub - station.lat)))
        ix = int(np.argmin(np.abs(lon_sub - station.lon)))
        if abs(lat_sub[iy] - station.lat) > MAX_STATION_DISTANCE or abs(lon_sub[ix] - station.lon) > MAX_STATION_DISTANCE:
            continue
        series.append((station, {key: _values(arr[:, iy, ix]) for key, arr in fields.items()}))

    return {
        "lat": [round(float(x), 3) for x in lat_sub],
        "lon": [round(float(x), 3) for x in lon_sub],
        "fields": fields,
        "steps": int(raw["t2"].shape[0]),
        "series": series,
    }


@transaction.atomic
def _save(run, data):
    run.series.all().delete()
    run.fields.all().delete()
    GraphcastStationSeries.objects.bulk_create(
        [GraphcastStationSeries(run=run, station=station, values=values) for station, values in data["series"]]
    )
    rows = []
    for key, arr in data["fields"].items():
        for step in range(data["steps"]):
            rows.append(GraphcastField(run=run, var=key, lead_h=step * source.STEP_H, values=_values(arr[step])))
    GraphcastField.objects.bulk_create(rows, batch_size=100)

    run.grid = {"lat": data["lat"], "lon": data["lon"]}
    run.status = GraphcastRun.Status.READY
    run.message = (
        f"지점 {len(data['series'])}곳 · 격자 {len(data['lat'])}×{len(data['lon'])} · "
        f"예보 {data['steps']}시점(0~{(data['steps'] - 1) * source.STEP_H}h)"
    )
    run.finished_at = timezone.now()
    run.save()


def fetch_run(init, source_path=None):
    """초기시각(UTC) 회분을 받아 저장한다. 실패하면 상태를 '실패'로 남기고 예외를 올린다."""
    if init.tzinfo is None:
        init = init.replace(tzinfo=dt_timezone.utc)
    src = source_path or source.run_url(init)
    run, _ = GraphcastRun.objects.update_or_create(
        init_time=init,
        defaults={"status": GraphcastRun.Status.RUNNING, "message": "", "source": src, "started_at": timezone.now(), "finished_at": None},
    )
    try:
        with _open(src) as f, h5py.File(f, "r") as h:
            data = _extract(h)
        _save(run, data)
    except Exception as exc:
        GraphcastRun.objects.filter(pk=run.pk).update(status=GraphcastRun.Status.FAILED, message=str(exc)[:300])
        raise
    run.refresh_from_db()
    return run


def parse_init(text):
    """'2026112412' 형식(UTC)을 datetime 으로."""
    return datetime.strptime(text, "%Y%m%d%H").replace(tzinfo=dt_timezone.utc)
