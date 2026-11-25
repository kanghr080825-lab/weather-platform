# BEGIN: jeraldinekr-max lightning model homepage integration
import importlib.util
import json
import pathlib
import threading
import uuid
from functools import lru_cache

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import render
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST


@lru_cache(maxsize=1)
def bridge():
    path = pathlib.Path(settings.BASE_DIR)/'experiments'/'prediction-ui'/'serve.py'
    spec = importlib.util.spec_from_file_location('lightning_test_bridge', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    threading.Thread(target=module.clean_expired, daemon=True).start()
    return module


@require_GET
def page(request):
    return render(request, 'core/lightning.html')


@require_GET
@xframe_options_sameorigin
def frame(request):
    html = (bridge().HERE/'preview.html').read_text(encoding='utf-8')
    # Meta values are generated internally, not taken from user input.
    meta = '<meta name="current-api" content="/planned/lightning/api/current"><meta name="latest-api" content="/planned/lightning/api/latest"><meta name="current-csrf" content="'+get_token(request)+'">'
    response = HttpResponse(html.replace('<head>', '<head>'+meta, 1))
    response['Cache-Control'] = 'no-store'
    return response


@require_POST
def current(request):
    if len(request.body) > 1024:
        return JsonResponse({'message': '요청 크기가 너무 큽니다.'}, status=413)
    module = bridge()
    with module.LOCK:
        active = next((job for job in module.JOBS.values() if job['status'] == 'running'), None)
        if active:
            return JsonResponse({'id': active['id']}, status=202)
        job_id = uuid.uuid4().hex
        module.JOBS[job_id] = {'id': job_id, 'status': 'running', 'message': 'GitHub 시험 작업을 준비합니다.'}
    module.update(job_id)
    threading.Thread(target=module.execute, args=(job_id,), daemon=True).start()
    return JsonResponse({'id': job_id}, status=202)


@require_GET
def progress(request, job_id):
    module = bridge()
    job = module.get_job(job_id)
    response = JsonResponse(job if job else {'message': '요청을 찾을 수 없습니다.'}, status=200 if job else 404)
    response['Cache-Control'] = 'no-store'
    return response


@require_GET
def latest(request):
    response = JsonResponse(bridge().latest_result())
    response['Cache-Control'] = 'no-store'
    return response
# END: jeraldinekr-max lightning model homepage integration


@require_GET
def historical(request, date):
    if date not in {'2026-11-23', '2026-11-24', '2025-07-17'}:
        return JsonResponse({'status': 'unavailable'}, status=404)
    path = bridge().HERE/'history'/(date+'.json')
    if not path.exists():
        return JsonResponse({'status': 'unavailable', 'message': '과거 예측 자료를 준비 중입니다.'}, status=404)
    return JsonResponse(json.loads(path.read_text(encoding='utf-8')))
