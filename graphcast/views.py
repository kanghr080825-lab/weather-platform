from datetime import timedelta

from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import services, source
from .models import GraphcastRun

DEFAULT_LEAD_H = 24


def _lead_choices(init, steps):
    choices = []
    for step in range(steps):
        lead = step * source.STEP_H
        valid = timezone.localtime(init + timedelta(hours=lead))
        choices.append({"h": lead, "label": f"+{lead}h · {valid:%m/%d %H}시 KST"})
    return choices


def _status_text(run):
    if run is None:
        if GraphcastRun.objects.filter(status=GraphcastRun.Status.RUNNING).exists():
            return "첫 자료를 받는 중입니다(수 분 걸릴 수 있습니다). 잠시 뒤 새로고침하세요."
        return "아직 받은 자료가 없습니다. 공개 원천을 확인해 백그라운드로 받기 시작했습니다. 잠시 뒤 새로고침하세요."
    text = f"마지막 준비 {timezone.localtime(run.finished_at):%m/%d %H:%M} · {run.message}"
    if GraphcastRun.objects.filter(status=GraphcastRun.Status.RUNNING, init_time__gt=run.init_time).exists():
        text += " · 더 새로운 회분을 받는 중입니다"
    return text


@require_GET
def index(request):
    services.kick()
    run = services.ready_run()
    steps = source.MAX_LEAD_H // source.STEP_H + 1
    if run:
        lead_choices = _lead_choices(run.init_time, steps)
    else:
        lead_choices = [{"h": h, "label": f"+{h}h"} for h in range(0, source.MAX_LEAD_H + 1, source.STEP_H)]

    return render(request, "graphcast/index.html", {
        "run": run,
        "init_kst": timezone.localtime(run.init_time) if run else None,
        "status_text": _status_text(run),
        "lead_choices": lead_choices,
        "default_lead": DEFAULT_LEAD_H,
        "var_choices": [(key, f"{label} ({unit})") for key, (label, unit, _) in source.FIELDS.items()],
    })


@require_GET
def field(request):
    """영역 예보도 한 장과 지점 값을 JSON 으로 준다 (var, lead 는 GET 인자)."""
    var = request.GET.get("var", "t2m_c")
    try:
        lead = int(request.GET.get("lead", DEFAULT_LEAD_H))
    except ValueError:
        return JsonResponse({"error": "lead 는 숫자여야 합니다"}, status=400)
    if var not in source.FIELDS or lead % source.STEP_H or not 0 <= lead <= source.MAX_LEAD_H:
        return JsonResponse({"error": "지원하지 않는 항목이나 예보시각입니다"}, status=400)

    run = services.ready_run()
    if run is None:
        return JsonResponse({"ready": False, "message": "준비된 자료가 없습니다"})
    row = run.fields.filter(var=var, lead_h=lead).first()
    if row is None:
        return JsonResponse({"ready": False, "message": "이 예보시각의 자료가 없습니다"}, status=404)

    label, unit, (low, high) = source.FIELDS[var]
    step = lead // source.STEP_H
    stations = []
    for item in run.series.select_related("station"):
        values = item.values.get(var, [])
        stations.append({
            "name": item.station.name,
            "lat": item.station.lat,
            "lon": item.station.lon,
            "value": values[step] if step < len(values) else None,
        })
    return JsonResponse({
        "ready": True,
        "var": var,
        "label": label,
        "unit": unit,
        "range": [low, high],
        "lead": lead,
        "valid": f"{timezone.localtime(run.init_time + timedelta(hours=lead)):%m/%d %H시 KST}",
        "init": f"{run.init_time:%m/%d %H}Z",
        "lat": run.grid.get("lat", []),
        "lon": run.grid.get("lon", []),
        "values": row.values,
        "stations": stations,
    })


@require_GET
def interp(request):
    """예보 해석 보고서(JSON): var, lead 는 GET 인자 (graphcast/interp.py)."""
    from . import interp as gc_interp

    var = request.GET.get("var", "t2m_c")
    try:
        lead = int(request.GET.get("lead", DEFAULT_LEAD_H))
    except ValueError:
        return JsonResponse({"available": False, "errors": ["lead 는 숫자여야 합니다"]}, status=400)
    if var not in source.FIELDS or lead % source.STEP_H or not 0 <= lead <= source.MAX_LEAD_H:
        return JsonResponse({"available": False, "errors": ["지원하지 않는 항목이나 예보시각입니다"]}, status=400)
    run = services.ready_run()
    if run is None:
        return JsonResponse({"available": False, "errors": ["준비된 자료가 없습니다"]})
    return JsonResponse(gc_interp.report(run, var, lead))
