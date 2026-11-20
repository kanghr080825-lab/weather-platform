# 주식 차트 대시보드 (교육용, Django) 코딩 규칙

이 파일은 Claude Code가 코드를 쓸 때 지키는 규칙이다. 진행 순서와 이유는 README.md, 제품 내용은 docs/ 의 기획 문서를 본다.

## 1. 스택
- Python(pip만 사용, uv 사용 안 함, 이 폴더 전용 `.venv`). Django, yfinance, pandas, numpy, plotly, jinja2(pandas Styler가 HTML을 만들 때 필요).
- Django만 쓴다. Django REST framework, django-ninja, FastAPI, Flask 등 다른 웹 프레임워크와 확장 패키지는 쓰지 않는다. JSON 응답은 `django.http.JsonResponse`로 만든다.
- 차트는 서버에서 plotly 파이썬(`plotly.graph_objects`, `make_subplots`)으로 figure를 만들어 JSON으로 보내고, 브라우저는 Plotly.js(`Plotly.react`)로 그리기만 한다. plotly.min.js는 설치된 plotly 파이썬 패키지 안의 파일을 쓴다.
- 표는 서버에서 pandas Styler(`DataFrame.style`)로 HTML을 만들어 보내고, 브라우저는 받은 HTML을 넣기만 한다.
- 화면은 Django 템플릿 1개(index.html) + 바닐라 JS. React, Vue, jQuery, Chart.js, D3, AG Grid, Tabulator, DataTables, matplotlib, seaborn, 빌드 도구(npm, webpack)는 쓰지 않는다. CDN은 쓰지 않는다.
- `requirements.txt`에 없는 패키지를 새로 설치해야 하면 먼저 이유를 보고하고 승인을 받는다.

## 2. 프로젝트 구조와 계층
```
manage.py
config/              settings.py, urls.py (프로젝트 설정, 앱 urls 포함만)
dashboard/           앱 하나
  errors.py          예외 클래스와 HTTP 코드 대응표 (InvalidInput 400, TickerNotFound 404, DataSourceError 502)
  data_service.py    가격 데이터: 공급자 함수(yfinance), 메모리 캐시, 디스크 캐시
  indicators.py      지표 계산 순수 함수
  services.py        유스케이스: (티커, 기간, 수정종가) -> 가격, 지표, 요약 dict
  validators.py      쿼리 인자 검증 -> 정규화된 값 또는 InvalidInput
  serializers.py     DataFrame -> JSON 안전 dict (ISO 날짜, NaN/inf -> null)
  charts.py          DataFrame + 토큰 -> plotly figure dict (공통 템플릿 포함)
  tables.py          DataFrame + 토큰 -> pandas Styler HTML (형식, CSS 클래스)
  tokens.py          docs/tokens.json 읽기와 CSS 변수 변환
  views.py           얇은 뷰: 검증 -> 서비스 -> 직렬화/차트/표 -> 응답, 예외는 데코레이터 하나에서 오류 응답으로
  urls.py
  templates/dashboard/index.html
  static/dashboard/app.js, style.css
  tests/             test_data_service.py, test_indicators.py, test_services.py,
                     test_charts.py, test_tables.py, test_api.py, fakes.py(가짜 공급자)
data/cache/          디스크 가격 캐시 (.gitignore)
docs/                기획 문서, architecture.md, tokens.json
```
의존 방향은 위에서 아래로만 흐른다. 아래 계층은 위 계층을 import하지 않는다.
```
views.py -> validators.py, services.py, serializers.py, charts.py, tables.py, tokens.py, errors.py
charts.py, tables.py -> (pandas, plotly, jinja2만. 토큰은 dict 인자로 받는다)
services.py -> data_service.py, indicators.py, errors.py
data_service.py -> errors.py (yfinance, pandas)
indicators.py -> (pandas, numpy만)
```
- `indicators.py`, `data_service.py`, `services.py`, `serializers.py`, `charts.py`, `tables.py`, `validators.py`, `errors.py`는 `django`를 import하지 않는다. Django를 아는 파일은 `views.py`, `urls.py`, `tokens.py`(settings 경로만), `config/`, 테스트뿐이다.
- `views.py`는 계산, 캐시, yfinance 호출을 하지 않는다. 뷰 함수 하나는 15줄 이내로 유지한다.
- `yfinance`를 import하는 파일은 `data_service.py` 하나뿐이다.
- 공급자는 `fetch(symbol) -> DataFrame` 모양의 함수 하나이고, `services.py`는 공급자를 인자로 받을 수 있다(테스트에서 `tests/fakes.py`의 가짜 공급자를 넣는다).
- 이 구조와 다르게 만들어야 하면 먼저 이유를 보고하고 docs/architecture.md를 고친 뒤 코드를 쓴다.

## 3. Django 설정
- 실행은 `python manage.py runserver 127.0.0.1:8502` 하나로 한다. 서버는 로컬에서만 연다. `0.0.0.0`으로 열지 않고 배포하지 않는다.
- `ALLOWED_HOSTS = ["127.0.0.1", "localhost"]`. `SECRET_KEY`는 환경변수 `DJANGO_SECRET_KEY`에서 읽고, 없으면 개발용 기본값을 쓴다는 주석을 단다.
- `INSTALLED_APPS`는 `django.contrib.staticfiles`와 `dashboard`만 둔다. admin, auth, sessions, messages는 넣지 않는다(로그인 금지, 사용자 데이터 저장 금지).
- 모델과 DB 테이블을 만들지 않는다. `DATABASES = {}`로 두고, 테스트는 `SimpleTestCase`를 쓴다.
- plotly.min.js는 설치된 plotly 파이썬 패키지 안의 파일을 뷰가 읽어서 서빙한다. 파일을 저장소에 복사하지 않는다.
- `/theme.css`는 tokens.json을 읽어 CSS 변수로 바꿔 주는 뷰다. `/api/config`는 tokens.json을 그대로 준다.

## 4. 코딩 규칙
- **이모티콘(이모지) 금지.** 코드, 주석, 문자열, 화면 문구, 로그, 커밋 메시지, 문서 어디에도 쓰지 않는다. 장식용 특수기호(체크 표시, 별, 화살표 그림 문자 등)도 쓰지 않는다. 화살표가 필요하면 `->`를 쓴다.
- **색상 코드 금지.** Python, JS, CSS, HTML에 `#ffffff`, `rgb()` 같은 색 값을 쓰지 않는다. 색, 폰트 크기, 차트 높이, 화면 문구는 docs/tokens.json에서만 온다. tokens.json은 키만 추가하고, 기존 값을 바꿔야 하면 이유를 먼저 보고한다.
- **화면 문구는 tokens.json에서만.** JS와 템플릿에 한국어 안내 문장을 직접 쓰지 않는다. 문구는 docs/brand.md의 문구 규칙과 금지 표현을 지킨다.
- Python: PEP 8, 들여쓰기 4칸, 한 줄 100자 이내. 공개 함수에는 타입 힌트와 한 줄 한국어 docstring을 단다. 상수는 대문자로 파일 위쪽에 모은다. 맨 `except:`와 `except Exception: pass`는 쓰지 않고 잡을 예외를 적는다. 라이브러리 코드에서는 `print` 대신 `logging`을 쓴다(`__main__` 확인용 실행은 예외).
- 파일을 읽고 쓸 때 항상 `encoding="utf-8"`을 지정한다. 경로는 `pathlib.Path`로 만든다.
- JS: `const`/`let`만 쓰고 `var`는 쓰지 않는다. 비교는 `===`. 전역 변수는 상태 객체 하나로 모은다. `fetch`마다 요청 번호를 붙이고, 응답이 왔을 때 최신 번호가 아니면 버린다(경쟁 상태 방지).
- CSS: 색과 크기는 `/theme.css`의 CSS 변수(`var(--...)`)만 쓴다.
- 주석은 "왜"를 적는다. 코드를 그대로 읽어 주는 주석은 쓰지 않는다.
- 한 함수가 50줄을 넘으면 나눈다.

## 5. API 규칙
- 경로: `/api/health`, `/api/config`, `/api/ticker/<symbol>/prices`, `/indicators`, `/summary`, `/chart`(plotly figure JSON), `/table`(Styler HTML 조각), `/stats`(기초 통계 Styler HTML 조각), `/export.csv`. 공통 쿼리 인자는 `period`, `adjusted`, `refresh`. `/chart`는 `kind`(candle/line/ohlc)와 `ma`(예: 5,20), `/table`은 `page`, `sort`, `order`를 더 받는다. 모두 GET만 허용한다.
- 티커는 영문, 숫자, `.`, `^`, `-`, `=` 만 허용하고 20자 이하.
- 오류 코드: 입력 오류(티커 형식, 없는 period 값, true/false가 아닌 adjusted·refresh)는 400, yfinance가 빈 데이터를 주는 없는 티커는 404, yfinance 실패에 디스크 캐시도 없으면 502. 오류 응답은 `{"error": {"code": ..., "message": "한국어 안내"}}` 한 가지 모양으로 통일한다.
- 날짜는 ISO 문자열, NaN과 inf는 null로 내보낸다.

## 6. 데이터 규칙
- 데이터 출처는 yfinance 하나다(샘플 CSV 없음). `auto_adjust=False`로 받아 `Open, High, Low, Close, Adj Close, Volume`을 쓴다.
- 조회 순서: (1) 같은 티커를 10분 안에 다시 조회하면 메모리 캐시 (2) 아니면 yfinance 호출 후 data/cache 에 저장 (3) yfinance가 실패하면 디스크 캐시를 쓰고 "마지막 저장 시각"과 함께 오래된 데이터라고 표시 (4) 디스크 캐시도 없으면 502. 응답에는 출처(yfinance/메모리 캐시/디스크 캐시)를 항상 담는다. `refresh=true`면 메모리 캐시를 건너뛴다.
- 디스크 캐시 파일명은 `^`를 `IDX_`로, `.`을 `_`로 바꾼다(예: ^GSPC -> data/cache/prices_IDX_GSPC.csv).
- yfinance가 `(가격, 심볼)` 이중 컬럼을 주면 첫 레벨만 쓴다. 시간대(tz)는 제거한다. `Close <= 0` 행은 버린다. 휴장일은 데이터가 없으므로 거래일 기준으로 계산한다.
- 수정종가 토글을 켜면 시가, 고가, 저가는 `Adj Close/Close` 비율로 조정한 근사값이라고 안내한다.
- 지표 정의: 수익률은 비율(0.1 = 10%). 연환산 변동성은 일수익률 표준편차 x sqrt(연 거래일). 연 거래일은 주식 252, 주7일 거래(코인)는 365로 데이터 간격에서 판단한다. MDD는 누적 최고점 대비 최대 낙폭. 샤프는 (연환산 평균수익률 - 무위험수익률) / 연환산 변동성이고 무위험수익률 기본값 0을 화면에 적는다. 이동평균 5/20/60/120, RSI 14, MACD 12/26/9, 볼린저 20/2.
- 야후 데이터는 지연되거나 틀릴 수 있고 예고 없이 막힐 수 있다. 이 한계를 화면에 적는다.

## 7. 금지
- 매매 주문, 투자 권유와 종목 추천, 로그인, 서버에 사용자 데이터 저장(가격 캐시 data/cache 제외), 실시간 자동 새로고침(새로고침은 사용자가 누르는 버튼으로만).
- 통화가 다른 종목의 가격 직접 비교(첫날 100으로 정규화만).
- 화면에는 "교육용이며 투자 권유가 아니다"라는 면책 문구를 항상 보여준다.

## 8. 작업 절차
- yfinance는 인터넷 호출이므로 호출 전에 반드시 알린다. 테스트는 네트워크 없이 가짜 공급자로 돌린다.
- 티커 하나만 바꿔도 모든 탭이 그 티커 기준으로 다시 계산되게 한다.
- 기능 하나를 끝낼 때마다 `python manage.py test dashboard`를 돌리고(그 시점에 있는 테스트 전부), 통과하면 커밋 1개를 만들고 docs/plan.md 추적표의 상태를 "완료"로 바꾼다.
- 커밋 메시지는 `기능: ...`, `수정: ...`, `문서: ...`, `테스트: ...` 중 하나로 시작하는 한국어 한 줄.
- 문서에 적는 행 수, 날짜, 컬럼명은 실제 yfinance 응답이나 data/cache 파일로 확인한 것만 쓰고, 확인하지 못한 것은 `[확인 필요]`로 표시한다.
- 기획 문서는 business_canvas.md -> worldview.md -> brand.md -> prd.md -> architecture.md -> tokens.json -> plan.md 순서로 만들고, 뒤 문서는 앞 문서를 읽고 쓴다. 문서끼리 부딪히면 CLAUDE.md > prd.md > architecture.md > plan.md > tokens.json > brand.md > worldview.md > business_canvas.md 순으로 따르고 어긋난 곳을 보고한다.
- 프롬프트에 [보고] 칸이 있으면 그 형식대로 보고한다. 없으면 바뀐 파일 목록, 의존 방향 위반 여부, 테스트 결과(통과/실패 수)를 보고한다.
- 프롬프트에 없는 파일, 기능, 패키지를 추가하지 않는다. 필요해 보이면 만들기 전에 제안만 한다.
- Windows: 서버를 종료해도 포트가 남으면 `netstat -ano | findstr :8502` 후 `taskkill /F /PID <번호>`.

## 9. 차트와 표 규칙
### 차트 (dashboard/charts.py -> Plotly.js)
- figure는 charts.py에서만 만든다. JS는 서버가 준 `{"data", "layout", "config"}`를 `Plotly.react`에 넣기만 하고, trace나 layout을 JS에서 만들거나 고치지 않는다.
- 공통 템플릿 함수 하나(`build_template(tokens)`)가 글꼴, 배경, 격자, 축선, 범례 위치, 여백, hoverlabel을 정하고 모든 figure가 이것을 쓴다. figure마다 색이나 글꼴을 따로 정하지 않는다.
- 가격, 거래량, RSI, MACD는 `make_subplots(rows=4, shared_xaxes=True)` 하나로 그린다. 행 높이 비율은 tokens의 차트 높이 키에서 온다.
- x축은 거래일만 이어지게 한다. 주식은 `rangebreaks`로 주말과 데이터에 없는 평일(휴장일)을 숨기고, 주7일 거래 종목은 숨기지 않는다. `rangeslider`는 끈다.
- `hovermode="x unified"`. hovertemplate에 숫자 형식을 지정한다: 가격은 천 단위 구분(원화는 소수 0자리, 그 외 2자리), 거래량은 천 단위 정수, 수익률은 %와 소수 2자리, 날짜는 YYYY-MM-DD.
- 상승/하락 캔들, 거래량 막대, MACD 히스토그램의 양/음 색은 tokens의 상승/하락 키에서만 온다. RSI에는 30/70 기준선, MACD에는 0 기준선을 그린다.
- config: `displaylogo=False`, `responsive=True`, 선택 도구(lasso, select)는 뺀다.
- 데이터가 비면 빈 figure에 tokens 문구로 안내 주석을 단다. 오류로 멈추지 않는다.

### 표 (dashboard/tables.py -> pandas Styler HTML)
- 표는 tables.py에서 `DataFrame.style`로 만들고 `to_html()`로 내보낸다. JS는 받은 HTML을 컨테이너에 넣기만 한다.
- 색은 인라인 스타일로 넣지 않는다. `Styler.set_td_classes`, `set_table_attributes('class="df-table ..."')`로 CSS 클래스만 붙이고, 색은 style.css에서 theme.css 변수로 준다. `background_gradient`, `bar`, `highlight_*`처럼 색 값을 인라인으로 넣는 Styler 기능은 쓰지 않는다(matplotlib도 쓰지 않는다).
- 형식은 `Styler.format`으로 정한다: 가격 천 단위 구분(원화 소수 0자리, 그 외 2자리), 거래량 천 단위 정수, 수익률 % 소수 2자리, 결측은 `-`(na_rep), 날짜 인덱스 YYYY-MM-DD. 출력은 `escape="html"`.
- pandas 노트북 표처럼 보이게: 인덱스 열은 굵게 왼쪽 고정, 머리글 고정(sticky), 숫자 열 오른쪽 정렬과 고정폭 숫자(tabular-nums), 줄무늬 행, 마우스 올린 행 강조, `caption`에 출처, 기간, 행 수.
- 조건부 클래스: 양수/음수(`is-up`/`is-down`, 색은 상승/하락 관례 키), 기간 최고/최저(`is-max`/`is-min`), 거래량 막대는 셀에 CSS 사용자 변수 `--bar`(0~100%)만 넣고 막대 색은 CSS에서 준다, 히트맵은 5단계 클래스(`heat-m2`, `heat-m1`, `heat-0`, `heat-p1`, `heat-p2`).
- 큰 표는 서버에서 자른다: 최근 날짜부터, 한 페이지 행 수는 tokens의 값, `sort`는 허용 목록(Date, Open, High, Low, Close, Adj Close, Volume, 일수익률)만 받는다.
- Styler의 `uuid`는 고정 문자열로 정해서 같은 입력이면 같은 HTML이 나오게 한다(테스트에서 비교하기 위해서).
