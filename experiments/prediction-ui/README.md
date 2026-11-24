# 낙뢰 예측 화면 시안

index.html을 브라우저로 열면 실행됩니다. 외부 패키지, CDN, 키가 필요하지 않습니다.

2025-08-13 03:00 KST의 실제 시험 모델 출력을 서울·수원·부산에 표시합니다. 해당 시각 대전 자료는 없어 자료 없음으로 표시합니다. 실시간 값이 아니며 확률 보정은 아직 검증을 통과하지 못했습니다.

거리 / 30분 내 발생확률 / 30분 성능 / 1시간 내 발생확률 / 1시간 성능 순서입니다. 일반 화면에서는 성능 열을 접어 두며 체크박스로 펼칩니다. 지점 선택, 시간 전환, 확률 설명을 지원합니다. 원형 도식은 거리 안내이며 위치·방향 예측 지도가 아닙니다.

성능은 14일 중 시험 4일 집계이며 학습 8일, 검증 2일입니다. 발생확률과 탐지율·오경보 비율을 구분합니다. 자료 없음은 0%로 대체하지 않습니다. 원본 fixture: lightning_ranges6_test_probabilities.csv.gz.

codex/lightning-homepage-integration-20261124 시험 브랜치 전용입니다. 기존 Django 코드 변경, main 병합 및 배포는 하지 않습니다. API 연결 시 키는 GitHub Secrets와 서버에서만 관리해야 합니다.


거리별 확률은 항상 표시합니다. 백엔드의 occurrence_30m_0_30km 등 occurrence_{30|60}m_{0_30km|30_50km|within50km} boolean 판정이 명시적으로 false일 때만 해당 셀을 -로 표시합니다. within50km가 false이면 같은 시간의 모든 거리도 -입니다. 판정 누락은 기존 확률을 유지하고 확률 자료 누락은 자료 없음으로 표시합니다. 현재 역사 fixture에는 판정 필드가 없습니다.

위치 지도는 Natural Earth 1:50m 경계를 로컬 SVG로 저장하고 경위도를 같은 도법으로 변환해 지점 마커를 표시합니다. 외부 네트워크 요청이 없습니다. 좌표 없는 대전은 마커를 숨깁니다. 작은 섬 등 상세 지형은 생략될 수 있습니다.
출처: https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_50m_admin_0_countries.geojson
이용 조건(public domain): https://www.naturalearthdata.com/about/terms-of-use/

## 현시점 기준 시험 연결

로컬 서버로 열어야 최신 예측 버튼이 동작합니다. Python 3.12 이상에서 `python experiments/prediction-ui/serve.py` 실행 후 http://127.0.0.1:8765 에 접속하세요. Git credential manager에 저장된 기존 GitHub 인증을 서버 메모리에서만 사용합니다. 브라우저에는 GitHub 토큰과 기상청 키를 전달하지 않습니다.

버튼은 시험 브랜치의 live/request.json 요청 메타데이터만 갱신합니다. GitHub Actions가 KMA_API_KEY Secret으로 레이더 4시점과 최근 낙뢰 6시간을 받아 고정된 여섯 출력 앙상블 모델로 추론합니다. 원본 관측파일은 Git 커밋에 넣지 않고 Actions 아티팩트에 1일 보관합니다. 결과 다운로드 ZIP도 .live-cache 에만 임시 저장하며 서버가 실행 중이면 24시간 후 1분 이내 삭제합니다. 서버 재실행 시 만료 파일도 정리합니다. 구글 드라이브 장기 저장 연결은 하지 않았습니다.

예측 기준은 요청 시각을 10분 간격으로 내림한 시각입니다. 레이더 제공 지연 시 최대 20분 전 기준까지 확인하고, 각 기준의 정확한 t-10/t-20/t-40/t-70분 자료와 헤더 생성 시각을 검증합니다. 불완전한 자료는 무발생으로 대체하지 않고 실패를 표시합니다. 발생 여부는 과거 검증 세트의 F1 기준값(전체 50km, 30분/1시간)을 사용하는 시험 판정입니다. 여름 14일 사례 모델을 다른 계절·10분 간격에 적용하는 성능은 검증되지 않았습니다. 기존 성능 열은 과거 시험 성능이며 최신 시점 성능이 아닙니다.

main 변경·병합·배포 없이 시험 브랜치만 사용합니다. 시간별 자동 실행은 추가하지 않았으며 현시점 버튼 요청만 실행합니다.

홈페이지 연결: 예보 > 낙뢰예측 모델, /planned/lightning/ 입니다. 로그인과 CSRF 검증을 유지합니다. 개발 시험은 단일 Django 프로세스로 실행하세요(작업 상태는 프로세스 메모리). KMA 키는 GitHub Secret만 사용합니다.

이 작업환경에서 홈페이지를 다시 켜려면 저장소 루트의 run_lightning_test.ps1을 실행하세요. 별도 시험 DB와 기존 문서의 시연 계정을 사용합니다.

## 기존 Render 화면 연결

최신 main 기준 별도 통합 브랜치입니다. 기존 기상모델 > 낙뢰예측모델 메뉴와 /planned/lightning/ URL을 그대로 사용하며 메뉴를 추가하지 않습니다. 기존 메뉴 파일 core/context_processors.py 는 변경하지 않습니다.

Render에서 이 브랜치를 선택하면 기존 주소로 표출됩니다. 현시점 수집 버튼의 Actions 실행을 위해 서버 환경변수 WEATHER_GITHUB_TOKEN 에 이 저장소에만 한정된 GitHub 인증이 필요합니다(Contents read/write: 요청 파일 갱신, Actions read: 작업·아티팩트 읽기). 토큰을 코드·채팅에 넣지 마세요. 기상청 KMA_API_KEY 는 GitHub Secrets에만 둡니다. Render에 GitHub 인증이 설정되지 않은 경우 과거 시연은 동작하고 최신 요청은 설정 필요 상태를 표시합니다. API 키나 기존 Git 자격증명을 자동으로 Render에 복사하지 않습니다.

Render 다중 worker에서도 작업 조회가 가능하도록 상태를 1일 수명의 임시 JSON 파일로 공유합니다. Actions 원본 아티팩트 보관 기간도 1일입니다. Google Drive 영구 보관은 사용하지 않습니다.

강수 검토: rain-model-review.md. 화면은 왼쪽 지도 / 오른쪽 위 강수 / 오른쪽 아래 낙뢰입니다. 현시점 요청은 같은 관측 원본에서 기존 강수1시간 분류기와 낙뢰6개 출력을 함께 계산합니다. 강수량·강수30분은 아직 제공하지 않습니다.
