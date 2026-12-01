# BEGIN: jeraldinekr-max local current-prediction bridge
"""Local test UI. KMA key remains in Actions; GitHub credential stays server-side in memory."""
import argparse
import base64
import datetime as dt
import http.server
import io
import json
import os
import pathlib
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = 'kanghr080825-lab/weather-platform'
BRANCH = 'main'
REQUEST_PATH = 'experiments/prediction-ui/live/request.json'
JOBS = {}
LOCK = threading.Lock()
CACHE = HERE/'.live-cache'
LATEST_CHECK = 0
RESULT_MAX_BYTES = 16*1024**2
TARGET_REGISTRY_VERSION = "airports-21-v1"


class BridgeError(Exception):
    pass


def github_token():
    # Render can provide a narrowly scoped GitHub token; KMA key remains in GitHub Secrets.
    configured = os.environ.get('WEATHER_GITHUB_TOKEN', '').strip()
    if configured:
        return configured
    if os.environ.get('RENDER'):
        raise BridgeError('Render 서버의 WEATHER_GITHUB_TOKEN 설정이 필요합니다. 기상청 키는 GitHub Secrets에 유지하세요.')
    # Use the existing approved Git credential helper only in local development.
    result = subprocess.run(['git', 'credential', 'fill'], input='protocol=https\nhost=github.com\n\n', capture_output=True, text=True, timeout=20, cwd=HERE)
    fields = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if not fields.get('password'):
        raise BridgeError('GitHub 인증이 없습니다. 이 컴퓨터의 Git 로그인을 확인해 주세요.')
    return fields['password']


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def github(path, token, data=None, binary=False, method=None):
    headers = {'Authorization': 'Bearer '+token, 'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'weather-platform-local-test'}
    raw = None if data is None else json.dumps(data).encode()
    if raw is not None:
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request('https://api.github.com/repos/'+REPO+'/'+path, data=raw, headers=headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=35) as response:
            content = response.read(64*1024**2+1)
    except urllib.error.HTTPError as exc:
        if binary and exc.code in (301, 302, 303, 307, 308):
            url = exc.headers.get('Location', '')
            if urllib.parse.urlparse(url).scheme != 'https':
                raise BridgeError('잘못된 아티팩트 다운로드 주소입니다.') from None
            # Signed artifact URLs must not receive the GitHub Authorization header.
            with urllib.request.urlopen(url, timeout=45) as response:
                content = response.read(64*1024**2+1)
        else:
            raise BridgeError(f'GitHub HTTP {exc.code}') from None
    if len(content) > 64*1024**2:
        raise BridgeError('아티팩트가 테스트 다운로드 한도를 초과했습니다.')
    return content if binary else (json.loads(content) if content else None)


def update(job_id, **fields):
    with LOCK:
        JOBS[job_id].update(fields)
        CACHE.mkdir(exist_ok=True)
        target=CACHE/('job-'+job_id+'.json')
        temporary=CACHE/('job-'+job_id+'-'+uuid.uuid4().hex+'.tmp')
        temporary.write_text(json.dumps(JOBS[job_id],ensure_ascii=False),encoding='utf-8')
        temporary.replace(target)


def get_job(job_id):
    if len(job_id)!=32 or any(c not in '0123456789abcdef' for c in job_id):
        return {}
    path=CACHE/('job-'+job_id+'.json')
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    with LOCK:
        return dict(JOBS.get(job_id,{}))


def execute(job_id):
    try:
        token = github_token()
        request = {'id': job_id, 'requested_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'action': 'predict', 'trigger': 'manual'}
        github('actions/workflows/weather-hourly-plan1.yml/dispatches', token,
               {'ref': BRANCH, 'inputs': {'action': 'predict', 'request_id': job_id,
                                        'requested_at': request['requested_at']}}, method='POST')
        update(job_id, message='GitHub 시험 작업 대기 중입니다.')
        deadline = time.monotonic()+30*60
        run = None
        while time.monotonic() < deadline:
            runs = github('actions/workflows/weather-hourly-plan1.yml/runs?event=workflow_dispatch&branch='+urllib.parse.quote(BRANCH, safe='')+'&per_page=30', token)['workflow_runs']
            candidates = [r for r in runs if r['path'] == '.github/workflows/weather-hourly-plan1.yml'
                          and r.get('display_title') == 'Weather prediction '+job_id]
            if candidates:
                run = candidates[0]
                update(job_id, run_url=run['html_url'], message='최신 자료 수집·전처리·모델 계산 중입니다.')
                if run['status'] == 'completed':
                    break
            time.sleep(5)
        else:
            raise BridgeError('시험 작업 대기 시간이 초과되었습니다. GitHub 실행 상태를 확인해 주세요.')
        artifacts = github(f"actions/runs/{run['id']}/artifacts", token)['artifacts']
        artifact = newest_artifact(artifacts, lambda a: a['name'] == 'weather-hourly-plan1-'+str(run['id']))
        if artifact is None:
            raise BridgeError('결과 아티팩트가 없습니다. GitHub 실행 로그를 확인해 주세요.')
        archive = github(f"actions/artifacts/{artifact['id']}/zip", token, binary=True)
        CACHE.mkdir(exist_ok=True)
        (CACHE/(job_id+'.zip')).write_bytes(archive)
        # Local raw cache expires after 24 hours, independently of new requests.
        for file in list(CACHE.glob('*.zip'))+list(CACHE.glob('job-*.json')):
            if time.time()-file.stat().st_mtime > 86400:
                file.unlink()
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            info = zipped.getinfo('result.json')
            if info.file_size > RESULT_MAX_BYTES:
                raise BridgeError('예측 결과 크기가 올바르지 않습니다.')
            result = json.loads(zipped.read(info))
        if result.get('request_id') != job_id:
            raise BridgeError('요청과 예측 결과의 식별자가 다릅니다.')
        if result.get('status') != 'success':
            raise BridgeError(result.get('message', '자료 수집에 실패했습니다.'))
        message = '강수·낙뢰 최신 예측 완료 · '+result.get('training', {}).get('message', result.get('training', {}).get('status', ''))
        update(job_id, status='success', result=result, message=message)
        CACHE.mkdir(exist_ok=True)
        temporary = CACHE/('latest-'+uuid.uuid4().hex+'.tmp')
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        temporary.replace(CACHE/'latest-result.json')
    except Exception as exc:
        update(job_id, status='error', message=str(exc) if isinstance(exc, BridgeError) else f'연결 처리 실패: {type(exc).__name__}')


def cached_airport_result(path):
    if path.exists():
        result = json.loads(path.read_text(encoding='utf-8'))
        if result.get('target_registry_version') == TARGET_REGISTRY_VERSION:
            return result
    return {'status': 'unavailable', 'message': '고정된 21개 비행장의 최신 예측을 준비 중입니다.'}


def newest_artifact(artifacts, matches):
    """A rerun may leave two artifacts with the same name; API order is not time order."""
    return max((a for a in artifacts if not a['expired'] and matches(a)),
               key=lambda a: a.get('created_at', ''), default=None)


def latest_result():
    global LATEST_CHECK
    path = CACHE/'latest-result.json'
    if time.time()-LATEST_CHECK < 120:
        return cached_airport_result(path)
    LATEST_CHECK = time.time()
    try:
        token = github_token()
        runs = github('actions/runs?status=completed&branch='+urllib.parse.quote(BRANCH, safe='')+'&per_page=20', token)['workflow_runs']
        allowed = ['.github/workflows/lightning-current-test.yml', '.github/workflows/weather-hourly-plan1.yml', '.github/workflows/forecast-horizons.yml']
        newest_failure = None
        for run in [r for r in runs if r['path'] in allowed][:5]:
            artifacts = github(f"actions/runs/{run['id']}/artifacts", token)['artifacts']
            artifact = newest_artifact(artifacts, lambda a: a['name'].startswith(('current-lightning-', 'weather-hourly-plan1-', 'weather-horizons-')))
            if artifact is None:
                continue
            raw = github(f"actions/artifacts/{artifact['id']}/zip", token, binary=True)
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                info = archive.getinfo('result.json')
                if info.file_size > RESULT_MAX_BYTES:
                    continue
                result = json.loads(archive.read(info))
            if result.get('status') != 'success':
                if newest_failure is None:
                    newest_failure = {'status': 'error', 'message': result.get('message', 'GitHub 계산 실패'),
                                      'run_url': run.get('html_url'), 'checked_at': run.get('updated_at')}
                continue
            if result.get('status') == 'success' and result.get('model_plan') == 'plan1' and result.get('target_registry_version') == TARGET_REGISTRY_VERSION:
                if newest_failure:
                    result['latest_refresh'] = newest_failure
                CACHE.mkdir(exist_ok=True)
                temporary = CACHE/('latest-'+uuid.uuid4().hex+'.tmp')
                temporary.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
                temporary.replace(path)
                return result
    except Exception as exc:
        error = str(exc) if isinstance(exc, BridgeError) else type(exc).__name__
        if not path.exists():
            return {'status': 'unavailable', 'message': '최신 예측 조회 실패: '+error}
        return cached_airport_result(path)


def clean_expired():
    while True:
        if CACHE.exists():
            for file in list(CACHE.glob('*.zip'))+list(CACHE.glob('job-*.json')):
                try:
                    if time.time()-file.stat().st_mtime >= 86400:
                        file.unlink()
                except FileNotFoundError:
                    pass
        time.sleep(60)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE), **kwargs)

    def json_response(self, code, value):
        raw = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def valid_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def do_POST(self):
        origin = self.headers.get('Origin')
        if not self.valid_host() or origin != f'http://127.0.0.1:{self.server.server_port}' or self.headers.get('Content-Type') != 'application/json':
            return self.json_response(403, {'message': '같은 로컬 화면에서만 요청할 수 있습니다.'})
        if self.path != '/api/current':
            return self.json_response(404, {'message': 'Not found'})
        if int(self.headers.get('Content-Length', '0')) > 1024:
            return self.json_response(413, {'message': 'Request too large'})
        self.rfile.read(int(self.headers.get('Content-Length', '0')))
        with LOCK:
            active = next((j for j in JOBS.values() if j['status'] == 'running'), None)
            if active:
                return self.json_response(202, {'id': active['id']})
            job_id = uuid.uuid4().hex
            JOBS[job_id] = {'id': job_id, 'status': 'running', 'message': 'GitHub 시험 작업을 준비합니다.'}
        update(job_id)
        threading.Thread(target=execute, args=(job_id,), daemon=True).start()
        self.json_response(202, {'id': job_id})

    def do_GET(self):
        if not self.valid_host():
            return self.json_response(403, {'message': 'Invalid host'})
        if self.path == '/api/latest':
            return self.json_response(200, latest_result())
        if self.path.startswith('/api/current/'):
            job = get_job(self.path.split('/')[-1])
            return self.json_response(200 if job else 404, job)
        # Raw inputs and model assets are never served to the browser.
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path not in ['/', '/index.html', '/preview.html', '/style.css', '/app.js', '/forecast-data.js', '/korea-map.svg', '/favicon.ico']:
            return self.json_response(404, {'message': 'Not found'})
        super().do_GET()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    threading.Thread(target=clean_expired, daemon=True).start()
    print(f'Local preview: http://127.0.0.1:{args.port}', flush=True)
    http.server.ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
# END: jeraldinekr-max local current-prediction bridge
