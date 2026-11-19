<!-- BEGIN: jeraldinekr-max | historical download result -->
# 과거자료 시험 결과 (2026-11-19 KST)

테스트 브랜치: `codex/historical-download-test-20261119`.
기존 파일 수정 및 main 병합 없음. 인증: Actions Secret `KMA_API_KEY`만 사용.

| 자료 | 요청 기간 | 확보 건수 | 결측 및 실패 |
|---|---|---:|---|
| 낙뢰 | 2025-07-15 14:00–15:00 KST | 9개 관측행 (첫 실행) | 지정한 결측 표지 0개. 이벤트 미발생과 수집 누락의 구분은 불가 |
| ASOS 서울 108, 강수량 포함 | 2025-07-15 13:00–15:00 KST | 14시·15시 각 1행, 합계 2/3시간 | 13시 HTTP 504; 기간조회 HTTP 403. 확보한 두 행의 결측 표지 합계 25개(14시 14, 15시 11). RN 계열 4열 중 각 행 1개 결측 표지 |
| 레윈존데 오산 47122 | 2025-07-15 00:00·12:00 UTC (09·21시 KST) | 확보 0, 원자료 건수 미확인 | 두 요청 모두 HTTP 403; 결측 평가 불가 |
| 천리안 2A호 IR105/KO | 2025-07-15 03:00·03:10 UTC (12:00·12:10 KST) | NetCDF 2개, 합계 1,620,000픽셀 | NetCDF 마스크 결측 0개. 파일 1,056,351 / 1,055,465 bytes |

결측 표지는 공란/NA/NaN/null 및 -9/-99/-999/-9999(.0 포함)를 탐색한 후보 집계다.
ASOS 다단 헤더의 동일 이름(RN, GST 등)은 묶여 집계되므로 RN의 시간/누적 세부 구분은 원문 헤더를 참조해야 한다.
무강수 0과 음수 결측 표지는 서로 바꾸지 않았다.
위성 마스크 결측 0은 모든 픽셀의 물리적 품질을 보증하지 않는다.
HTTP 403의 원인은 응답 코드만으로 확정할 수 없으며 해당 API 활용신청/키 권한 확인이 필요하다.
실패 요청을 포함해 워크플로는 정직하게 failure로 끝나며 성공 파일 및 보고서는 업로드한다.

- [첫 실행](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44442049351)
- [첫 실행 낙뢰·위성·JSON 아티팩트](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44442049351/artifacts/14491835674)
- [ASOS 정시조회 추가 시험](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44442222966)
- [추가 시험 ASOS·위성·JSON 아티팩트](https://github.com/kanghr080825-lab/weather-platform/actions/runs/44442222966/artifacts/14490549342)

아티팩트 보관기간: 7일. 재실행하면 새로 API를 호출하므로 건수는 실행별 보고서를 확인한다.

공식 API 문서: [고층](https://apihub.kma.go.kr/apiList.do?seqApi=4), [지상](https://apihub.kma.go.kr/apiList.do), [위성](https://apihub.kma.go.kr/apiList.do?seqApi=6).
<!-- END: jeraldinekr-max | historical download result -->
