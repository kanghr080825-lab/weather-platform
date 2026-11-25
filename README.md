# 지능형 전군 통합 기상지원 플랫폼 — Django 초안

`pdf/지능형 전군 통합 기상지원 플랫폼 설계서(안).pdf` 를 바탕으로, 현행 **국방기상지원체계**(공군기상정보시스템·국방기상지원체계·기상정보지원기)를 대체할 플랫폼의 **동작하는 초안**입니다.
모든 관측값·예보·문서·영상은 **시연용 합성 데이터**입니다.

## 실행

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo          # 합성 데이터 + 데모 계정 생성
python manage.py runserver
```

http://127.0.0.1:8000 접속 → 로그인

| 계정 | 역할 | 취급 등급 | 비고 |
|---|---|---|---|
| `forecaster` | 예보관 | 대외비 | 승인·반려·배포 가능, 답변 상세도 최대 |
| `operator` | 작전요원 | 평문 | 대외비 문서가 검색·답변에서 제외됨 |
| `commander` | 지휘관 | 대외비 | 답변이 요약 위주 |
| `admin` | 체계관리자 | 비밀 | `/admin` 관리 화면 |

비밀번호는 모두 `Wx-demo-2026!` (환경변수 `DEMO_PASSWORD` 로 변경 가능, **시연 전용**).

북한 GTS 지점(관측 상황판 > 관측·예보 > 북한 GTS)은 `seed_demo` 에 포함되어 있습니다. 기존 DB를 지우지 않고 북한 지점만 추가하려면 `python manage.py seed_gts`.

## Render 배포 (새 디자인 시연 서비스)

이 저장소에는 Render 설정(`render.yaml`, `build.sh`)이 들어 있습니다.

1. Render 대시보드 → **New → Blueprint** → 이 GitHub 저장소 선택 → `weather-platform` 서비스 생성
2. 환경변수 `DEMO_PASSWORD` 에 시연 계정 비밀번호 입력 (README 의 기본값을 쓰지 않기)
3. 배포가 끝나면 `https://weather-platform.onrender.com` (실제 이름은 Render 가 정함) 접속

- 빌드 때마다 `migrate` → `seed_demo` 를 실행합니다. 무료 플랜은 디스크가 재배포·재시작 때 초기화되므로 시연 데이터도 그때 새로 만들어집니다.
- 운영 모드(`DJANGO_DEBUG=0`)에서 정적 파일은 WhiteNoise, 합성 위성·레이더 영상은 `DJANGO_SERVE_MEDIA=1` 로 Django 가 제공합니다(시연용).
- 서비스 주소는 `RENDER_EXTERNAL_HOSTNAME` 으로 자동 허용됩니다. 다른 도메인을 쓰면 `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` 를 지정하세요.

## 설계서 대비 구현 범위

| 설계서 | 구현 위치 | 초안 상태 |
|---|---|---|
| FR-01 수집·QC·표준화 | `observations/management/commands/ingest_observations.py`, `observations/qc.py` | CSV 수집 → KST→UTC, m/s→kt, hPa→inHg, 지점 매핑, 범위·결측·시간역전 QC |
| FR-02 색인·시공간 검색 | `knowledge/indexer.py`, `knowledge/search.py`, `IndexEntry`(4.3 공통 메타데이터) | BM25 키워드 + 보안등급·유형·지점·시간 필터. 숫자는 색인하지 않음 |
| FR-03 근거 표시 답변 | `assistant/agents/*`, `assistant/llm.py` | 오케스트레이터 + 전문 에이전트 6종, 근거 카드·실행 로그·신뢰도 |
| FR-04 작전영향 평가 | `operations/impact.py` | 기지·임무별 임계값 규칙 엔진(가/제한/불가), 측풍 계산, 기지별 기준 덮어쓰기 |
| FR-05 반복업무 초안 | `review/services.py:build_briefing`, `generate_briefing` 명령 | 정시 브리핑 초안 자동 생성 |
| FR-06 지도 표출·대화 연동 | `core/views.py`, `static/js/map.js` | 시간 슬라이더, 작전영향 색상, 레이더·위성 오버레이, 영역 드래그 AOI, 답변→지도 |
| FR-07 검토·승인·배포 | `review/` | 초안→검토요청→승인/반려(사유 필수)→배포, 버전·이력 |
| FR-08 현행 기능 승계 | 실황(공군/민간/기상청), AMOS 다이얼, 위성·레이더, TAF·특보, 수치예보, PIREP, 광명제원, 게시판 | 미세먼지·우주기상·장기전망은 2단계 자리만 |
| FR-10 강수·뇌우 탐지 | `imagery/services.py` | 반사도 임계값 + 연결요소, 이동벡터, 캡션 생성 → 색인 |
| NFR-02 근거 없는 수치 금지 | `assistant/llm.py:ungrounded_numbers` | LLM 답변 숫자가 근거에 없으면 정형 답변으로 대체 |
| 9장 보안 | settings, `core/models.py`, `knowledge/search.py` | 로그인 필수, 역할·취급등급 접근통제, 프롬프트 인젝션 문서 색인 차단, 감사 로그, 외부 CDN·외부 AI API 미사용 |

## 구조

```
config/        설정 (PLATFORM: LLM·검색·탐지 플러그인 교체 지점)
core/          지점·사용자 역할·감사로그·GIS 지도 홈·데모 데이터
observations/  지상관측(AMOS·ASOS·METAR) 수집·QC·실황·AMOS
forecasts/     예보문·수치예보 지점값·특보
imagery/       위성·레이더 영상과 탐지
operations/    작전영향 규칙 엔진·PIREP·광명제원
knowledge/     문서·게시판·검색 색인
assistant/     대화형 에이전트 (parser → orchestrator → specialists → llm)
review/        예보관 검토·승인 워크플로
climate/       기상통계: 조건별통계·기온분석·강수량 분석·다중지점 통계 (일 기후자료, 합성 1991~2025)
```

기상통계 합성 일자료만 다시 만들려면 `python manage.py seed_climate` (약 30초, 기존 기상통계 자료를 지우고 재생성).

## AI 구성요소 교체 (설계서 3.1 "교체 가능한 AI")

- **LLM**: 기본은 `template`(LLM 없이 근거를 정형 문장으로 조립, 환각 없음). 국방망 내부 추론서버가 있으면
  `LLM_BACKEND=openai_compatible LLM_ENDPOINT=http://<내부주소> LLM_MODEL=<모델명>` (vLLM·Ollama 등 OpenAI 호환 API).
  외부 클라우드 API 주소는 설정하지 않습니다.
- **검색**: `PLATFORM["SEARCH_BACKEND"]` — 운영 시 pgvector 등 벡터+BM25 하이브리드와 재순위화 모델로 교체.
- **탐지**: `PLATFORM["DETECTOR"]` — 운영 시 객체탐지(YOLO 계열) 모델로 교체.

## 결정이 필요한 사항

1. **기술스택**: 설계서 NFR-04는 *전자정부 표준프레임워크*(Java/Spring)를 명시합니다. 이 초안은 요청에 따라 Django로 작성했으므로, 보안성 검토 기관과 Python 스택 허용 여부를 사전 협의해야 합니다.
2. **운영 DB**: SQLite(초안) → PostgreSQL + TimescaleDB(시계열) + pgvector(벡터) + 객체저장소(영상), 격자는 Zarr/NetCDF.
3. **임계값·규정**: 데모 임계값과 문서는 가상입니다. 실제 기지·임무별 최저기상 기준을 입력해야 합니다.
4. **지도**: 통계청 2013 시도 경계(`static/data/kostat_provinces_2013.json`, 출처 southkorea-maps)와 북측 개략 해안선을 그립니다. 운영 시 폐쇄망 내부 타일 서버(`MAP_TILE_URL`)와 OpenLayers/CesiumJS 연동이 필요합니다.
5. **북한 GTS 지점**: WMO 번호·좌표는 개략값입니다. WMO 지점목록(OSCAR)으로 검증해야 합니다.

## 테스트

```bash
python manage.py test
```
작전영향 판정·측풍, QC, 질의 파싱(설계서 6.2 시나리오), 보안등급 필터·인젝션 차단, 근거 수치 검증, 승인 권한, 광명제원, 질의 API·전 화면 렌더링을 검사합니다.

## 강수·낙뢰 예측 모델 설명

현재 모델의 입력 자료, 학습 방식, 확률·강수량 보정, 실제 보정계수와 판정 기준은 [한국어 모델 설명](docs/weather-prediction-model.md)에 정리했습니다. 전체 수치는 [수치 부록](docs/weather-model-values.json)에서 확인할 수 있습니다.
