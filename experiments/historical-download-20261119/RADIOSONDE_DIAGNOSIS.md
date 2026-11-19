<!-- BEGIN: jeraldinekr-max | radiosonde diagnosis -->
# 레윈존데 HTTP 403 원인 확인

2026-11-19 KST 실행: https://github.com/kanghr080825-lab/weather-platform/actions/runs/44442776045

## 확인된 원인
GitHub Actions Secret KMA_API_KEY로 호출한 upp_temp.php는 서버에서 다음 JSON 메시지와 HTTP 403을 반환했다.

> 활용신청이 필요한 API 입니다. 활용신청 후 다시 시도해 주십시오.

즉 현재 키의 레윈존데관측 API 활용신청 권한이 활성화되어 있지 않다.
미신청/승인 대기/다른 계정의 키 여부 등 계정 내부 상태는 조회하지 않았으므로 구분할 수 없다.

## 대조시험
- 인증키 없음: HTTP 401, 유효한 인증키가 아니라는 메시지.
- 인증키 있음, 공식 예제 201806210000 / stn=0: HTTP 403, 활용신청 필요.
- 202507150000 / stn=0, 122, 47122: 모두 같은 HTTP 403 메시지.
- 202611180000 / stn=0: 같은 HTTP 403 메시지.
- 같은 키의 upp_idx.php: HTTP 200, 관측 후보행 27개 확보.
- 같은 키의 kma_sfctm2.php: HTTP 200, 관측 후보행 1개 확보.

현재 차단 원인은 시간/지점 선택이나 키 전체 무효가 아니라 upp_temp.php에 대한 API별 활용 권한이다.
다만 권한 통과 전이므로 stn=47122가 이 API의 올바른 지점값인지는 아직 확인하지 못했다.
upp_idx.php의 안정도 분석자료는 고도별 기온/습도/바람 연직 관측자료를 대체하지 않는다.

## 다음 조치
현재 Secret 키를 발급한 기상청 API허브 계정으로 공식 고층관측 페이지의 '1.1 레윈존데관측' API 활용신청을 완료하고 활성 상태를 확인한다.
그 후 같은 Secret으로 stn=0 공식 예제와 과거 구간을 재시험한다.
다른 계정의 키로 신청했다면 해당 계정에서 발급한 키로 GitHub Secret KMA_API_KEY를 갱신해야 한다.
키를 채팅이나 코드에 기록하지 않는다.

공식 문서: https://apihub.kma.go.kr/apiList.do?seqApi=4
진단 응답 및 대조자료(7일 보관): https://github.com/kanghr080825-lab/weather-platform/actions/runs/44442776045/artifacts/14492725201

기존 코드 파일과 main 변경 및 병합 없음. 새 진단 워크플로와 이 문서만 테스트 브랜치에 추가.
<!-- END: jeraldinekr-max | radiosonde diagnosis -->
