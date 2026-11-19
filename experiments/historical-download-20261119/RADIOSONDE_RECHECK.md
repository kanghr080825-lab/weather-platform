<!-- BEGIN: jeraldinekr-max | radiosonde permission recheck -->
# 레윈존데 재확인 결과
2026-11-19 KST. 사용자 확인 경로: /api/typ01/url/upp_temp.php.

앞선 활용신청 필요 HTTP 403과 달리, 현재 같은 GitHub Secret KMA_API_KEY를 참조한 요청은 HTTP 200으로 관측자료를 수신했다. 계정 설정을 직접 조회하지 않았으므로 어떤 설정 변경으로 해소됐는지는 확인하지 않았다.

| 시각/지점 | 확보 관측행 | 결측 표지 후보 셀 |
|---|---:|---:|
| 2025-07-15 00 UTC (09시 KST), 오산 47122 | 58 | 127 |
| 2026-11-18 00 UTC (09시 KST), 전체 지점 | 861 | 2181 |

결측은 -9/-99/-999/-9999(.0 포함), NA/NaN/null 표지의 후보 집계이며 고도별 보고요소 차이와 품질판정은 반영하지 않았다. 관측행 수는 비양 횟수가 아닌 고도별 행 수다.
오산 표지 분포는 1부터 센 열번호 기준 4열 43, 5열 9, 6열 9, 7열 33, 8열 33개.
원문 헤더/FLAG를 함께 해석하기 전에는 이를 수집 누락률로 해석하면 안 된다.

공식 2018년 예제 및 일부 전체지점 과거 조회는 30초 타임아웃이었다.
후속 재다운로드에서 2025-07-15 00 UTC 오산 요청은 HTTP 504였지만 앞선 성공 응답을 아티팩트에 보존했고 그 파일로 결측을 계산했다.
2025-07-15 12 UTC 오산 요청은 HTTP 200, 숫자로 시작하는 관측행 0개(597 bytes)였다. 이는 완전한 자료 확보를 뜻하지 않는다.

권한 차단은 현재 해소됐으나 서버 타임아웃/504 및 특정 시각의 빈 자료는 별도 과제로 남는다.
키 없이 요청하면 여전히 HTTP 401이며, 키를 코드/채팅에 기록하지 않았다.
기존 코드/main 수정 및 병합 없음. 테스트 브랜치에 새 파일만 추가.

- [권한 재확인 실행](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44443964819)
- [보존 자료 결측 집계 및 다운로드](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44444560216/artifacts/14493115464)
- [후속 재다운로드 실행](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44444369449)

아티팩트 보관기간 7일.
<!-- END: jeraldinekr-max | radiosonde permission recheck -->
