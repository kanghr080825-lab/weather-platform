# 같은 망(LAN)의 다른 PC에서 접속할 수 있도록 시연 서버를 실행한다.
# 사용: run_lan.bat 더블클릭 (또는 PowerShell에서 .\run_lan.ps1)
# 주의: 개발용 서버(DEBUG 켜짐)이므로 시연 중에만 켜 두고, 끝나면 창을 닫는다.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$port = 8000

$ips = @(Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    Select-Object -ExpandProperty IPAddress)

$env:DJANGO_ALLOWED_HOSTS = (@("localhost", "127.0.0.1") + $ips) -join ","

Write-Host ""
Write-Host "=== 지능형 전군 통합 작전기상지원 플랫폼 - 같은 망 시연 서버 ===" -ForegroundColor Cyan
Write-Host "다른 PC에서 아래 주소로 접속하세요:"
foreach ($ip in $ips) { Write-Host ("   http://{0}:{1}" -f $ip, $port) -ForegroundColor Green }
Write-Host ("이 PC에서는: http://127.0.0.1:{0}" -f $port)
Write-Host "접속이 안 되면 방화벽에서 TCP $port 인바운드 허용이 필요합니다."
Write-Host "종료하려면 이 창에서 Ctrl+C 를 누르세요."
Write-Host ""

& "$PSScriptRoot\.venv\Scripts\python.exe" "$PSScriptRoot\weather_platform\manage.py" runserver "0.0.0.0:$port"
