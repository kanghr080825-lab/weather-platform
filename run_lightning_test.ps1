# BEGIN: jeraldinekr-max isolated lightning homepage test launcher
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$taskRoot = Split-Path $PSScriptRoot -Parent
$pythonPath = Join-Path $taskRoot 'prediction-data-review-20261123\.radar-review-env\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw '분석용 Python 환경이 없습니다. README의 홈페이지 실행 환경을 먼저 준비해 주세요.'
}
$cachePath = Join-Path $PSScriptRoot 'experiments\prediction-ui\.live-cache'
New-Item -ItemType Directory -Path $cachePath -Force | Out-Null
$env:DJANGO_DB_PATH = Join-Path $cachePath 'website-test.sqlite3'
& $pythonPath weather_platform/manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw '시험 DB 초기화에 실패했습니다.' }
@'
import os,sys
sys.path.insert(0,'weather_platform')
os.environ['DJANGO_SETTINGS_MODULE']='config.settings'
import django
django.setup()
from django.contrib.auth import get_user_model
user,created=get_user_model().objects.get_or_create(username='forecaster')
if created:
    user.set_password(os.environ.get('DEMO_PASSWORD','Wx-demo-2026!'))
    user.save()
'@ | & $pythonPath -
if ($LASTEXITCODE -ne 0) { throw '시험 계정 준비에 실패했습니다.' }
Write-Host '낙뢰예측 시험 홈페이지: http://127.0.0.1:8000/forecast/lightning/'
Write-Host '시연 계정은 weather_platform/README.md를 참고하세요. 종료: Ctrl+C'
& $pythonPath weather_platform/manage.py runserver 127.0.0.1:8000 --noreload
# END: jeraldinekr-max isolated lightning homepage test launcher
