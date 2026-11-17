from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from core.utils import audit

from . import analysis as an


def _params(request):
    q = request.GET
    element = q.get("element") if q.get("element") in an.ELEMENTS else "temp"
    el = an.ELEMENTS[element]
    stat = q.get("stat") if q.get("stat") in el.stats else el.default_stat
    groups = [g for g in q.getlist("group") if g in an.GROUPS] or list(an.DEFAULT_GROUPS)
    return element, stat, groups


@require_GET
def analysis(request):
    cov = an.coverage()
    last = cov[1] if cov else timezone.localdate()
    first = cov[0] if cov else last
    return render(request, "climate/analysis.html", {
        "elements": [{"key": e.key, "label": e.label, "unit": e.unit, "stats": e.stats, "default_stat": e.default_stat,
                      "decimals": e.decimals, "palette": e.palette} for e in an.ELEMENTS.values()],
        "stat_labels": an.STAT_LABEL, "groups": an.GROUPS, "default_groups": an.DEFAULT_GROUPS,
        "cov_first": first.isoformat(), "cov_last": last.isoformat(), "has_data": cov is not None,
        "cfg": {
            "elements": {e.key: {"label": e.label, "unit": e.unit, "stats": list(e.stats), "defaultStat": e.default_stat,
                                 "decimals": e.decimals, "palette": e.palette} for e in an.ELEMENTS.values()},
            "statLabels": an.STAT_LABEL, "first": first.isoformat(), "last": last.isoformat(),
        },
    })


@require_GET
def api_analysis(request):
    """지점별 통계: ?element=temp&stat=mean&mode=day|month|range&date=|month=|start=&end=&group=AF&group=CIVIL"""
    element, stat, groups = _params(request)
    try:
        start, end, desc = an.parse_period(request.GET.get("mode", "day"), request.GET)
        stations, summary = an.station_stats(element, stat, start, end, groups)
    except an.PeriodError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    el = an.ELEMENTS[element]
    audit(request, "data_analysis", f"{element}/{stat}", period=desc, groups=groups)
    return JsonResponse({
        "element": element, "stat": stat, "label": el.label, "unit": "회" if stat == "count" else el.unit,
        "stat_label": an.STAT_LABEL[stat], "decimals": 0 if stat == "count" else el.decimals,
        "palette": el.palette, "period": desc, "start": start.isoformat(), "end": end.isoformat(),
        "days": (end - start).days + 1, "stations": stations, "summary": summary,
    })


@require_GET
def api_analysis_series(request):
    """한 지점의 일별 변화: 위 파라미터 + station=코드"""
    element, stat, _ = _params(request)
    try:
        start, end, desc = an.parse_period(request.GET.get("mode", "day"), request.GET)
        station, series = an.station_series(element, stat, request.GET.get("station", ""), start, end)
    except an.PeriodError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    el = an.ELEMENTS[element]
    return JsonResponse({"station": station.name, "code": station.code, "label": el.label, "stat_label": an.STAT_LABEL[stat],
                         "unit": "회" if stat == "count" else el.unit, "decimals": 0 if stat == "count" else el.decimals,
                         "period": desc, "series": series})
