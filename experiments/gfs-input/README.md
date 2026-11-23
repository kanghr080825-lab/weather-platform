# GFS 모델 입력 연결 실험 — 2026-11-23

기존 파일은 변경하지 않는 독립 실험입니다. 기준 브랜치는 `data/weather-observation-archive`, 작업 브랜치는 `codex/gfs-model-adapter-20261123`입니다. main 병합·운영 배포를 하지 않습니다.

## 실제 코드 조사

- `weather-data/gfs/collect_gfs_korea.py`: NOMADS GFS 0.25도 한국 주변 GRIB2와 JSON 수집. CAPE/RH/TMP/UGRD/VGRD/APCP 요청. 사이클·유효시각·다운로드시각 기록.
- `.github/workflows/noaa-gfs-korea-archive.yml`: 현재 실행은 f006 한 장을 artifact로 저장. Git에 원본을 보관하지 않음.
- `weather_platform/imagery/received.py`: GK2A PNG 파일명으로 시각을 색인하는 표출 코드. 좌표와 물리량을 복원하는 모델 전처리기가 아님.
- `weather_platform/imagery/synthetic.py`: 시연용 합성 영상 생성기.
- 별도 로컬 작업 트리 `algorithm-review/experiments/algorithm-review/prepare.py`: 2016–2025년 여름 ASOS, 과거 낙뢰, 전국 고층 대표값. 기존 시간은 timezone 없는 값이며 실제 가용시각이 기록된 통합 원장이 아님. 1시간 타깃만 생성.
- 같은 폴더 `benchmark.py`, `fusion.py`, `ensemble.py`: 실제 scikit-learn 학습·평가 코드. `results/models/`에 16개 joblib 파일이 존재함. 운영 웹에 연결된 GFS 모델은 발견하지 못함. 레이더·위성은 기존 평가에서 제외됨.
- `prediction-frontend/experiments/prediction-ui/app.js`: 고정 시연 확률. 실제 모델 출력으로 취급하지 않음.

따라서 “실제 AI 모델 없음”은 정확하지 않습니다. **기존 오프라인 모델은 존재하지만 GFS·레이더·위성을 함께 쓰는 운영 모델은 확인되지 않았습니다.** 기존 fitted 모델에 열만 추가하면 입력 스키마가 달라져 사용할 수 없으므로, 같은 로지스틱 회귀 계열을 새 입력으로 재학습하는 비교기를 추가했습니다. 기존 joblib를 덮어쓰거나 역직렬화하지 않습니다.

## 입력과 정렬 규칙

`adapter.py`는 수집기의 GRIB2+같은 이름 JSON을 직접 읽습니다. ecCodes로 발표 사이클·예보 유효시각·단위·누적구간·파일 크기를 검증하고 SHA256을 기록합니다. 2m 온습도, 10m 바람, 지상 CAPE/APCP, 500/850hPa 온습도·바람을 구분합니다. TMP는 K, RH는 %, 바람은 m/s, CAPE는 J/kg, APCP는 kg/m²(동일 수치 mm)입니다.

예측 판단시각보다 다운로드 완료가 늦은 파일은 사용하지 않습니다. 발표시각만으로 가용성을 추정하지 않습니다. 가용한 최신 사이클(24시간 이내), 가장 가까운 유효시각(기본 ±180분)을 선택하며 시간 보간·미래 발표 역사용은 없습니다. 선택된 유효시각 차이와 사이클 경과시간을 입력에 남깁니다. APCP는 원래 누적량과 누적구간 길이를 유지하며 30분 강수량으로 나누지 않습니다. 동일 필드의 중복 값·누적구간이 다르면 오류로 중단합니다.

공간 연결은 구면거리 최근접 격자(최대 40km), 수집영역 120–135E / 30–43N 안에서만 합니다. 고해상도 국지 예측으로 해석하면 안 됩니다. 원시 수집 데이터는 `data/` 아래에 두며 Git에서 제외합니다.

정규화 CSV 입력 계약(시각은 모두 `Z` 또는 명시적 offset 필수):

| 파일 | 필수 열 | 의미 |
|---|---|---|
| anchors.csv | site_id, latitude, longitude, time | 예측 지점·판단시각. 동일 지점 이동 시 별도 ID |
| observations.csv | source, feature, value, latitude, longitude, observed_at, available_at | source는 asos/radar/satellite, 보정된 숫자 물리량 |
| labels.csv | site_id, kind, start, end, value, known | kind는 rain/lightning. 강수는 구간 mm, 낙뢰는 지점 10km 이내 구간 발생 수. known은 true/false |

ASOS는 5km/60분, 레이더는 5km/15분, 위성은 10km/20분 이내 최근 관측을 연결합니다. 관측시각과 실제 가용시각 모두 판단시각 이하인 자료만 씁니다. PNG 영상만으로 물리량을 만들어 넣지 않습니다. 기존 ASOS 및 레이더·위성 원본은 각 자료의 QC·좌표·실제 수신시각을 확보해 위 계약으로 변환해야 하며, 수신시각이 없는 과거자료를 임의 지연 가정으로 운영 검증에 넣지 않습니다. 기존 benchmark의 timezone 없는 시각도 원자료 시간대를 명시해 변환해야 합니다.

결측은 NaN과 결측 마스크로 유지하고 관측 -999/-9999 및 비유한값을 제외합니다. 자료별 다른 결측 부호는 canonical 입력 작성 전에 QC해야 합니다. 중앙값 대체와 표준화는 학습 구간으로만 fit합니다. 완전 결측 열도 유지합니다.

강수·낙뢰 × 30·60분 네 타깃을 독립 생성합니다. (t,t+h] 구간을 known 관측이 빈틈·중복 없이 덮을 때만 0/1을 만듭니다. 미수집·빈 응답을 0으로 바꾸지 않습니다. 시간별 자료로 30분 정답을 만들지 않습니다. 낙뢰의 10km 공간 집계와 관측 누락 여부는 canonical label 생산자가 검증해야 합니다.

## 실행

Python 환경에 requirements.txt를 설치한 뒤 이 폴더에서 실행합니다.

```powershell
python -m pytest -q
python audit.py
python experiment.py --anchors data/anchors.csv --observations data/observations.csv --labels data/labels.csv --grib-dir data --baseline asos_TMP,radar_reflectivity,satellite_ir --train-end 2024-01-01T00:00Z --validation-end 2025-01-01T00:00Z --output data/experiment
```

입력 feature 이름은 `source_feature`입니다. baseline은 명시적 숫자 열 목록만 허용하며 y_/gfs_/시간·지점 메타데이터를 제외합니다. anchors에 추가할 사전 계산 특성은 시점 누수 검증을 먼저 수행해야 합니다. 기존 ASOS·낙뢰·고층 특성도 이 원칙을 만족한 숫자 열만 사용할 수 있습니다.

비교는 동일 행·동일 시간 분할에서 GFS 미포함/포함 모델을 각각 새로 학습합니다. 타깃 종료가 다음 구간에 걸치는 학습·검증 행은 제거합니다. 검증에서만 F1 임계값을 선택하고 테스트에 고정 적용합니다. AP, ROC AUC, Brier, POD, FAR, CSI와 테스트 AP 차이를 저장합니다. 각 분할에 양·음성이나 GFS가 없으면 blocked로 기록하고 성능 수치를 만들지 않습니다. 단일 분할의 작은 개선은 유의한 개선을 입증하지 않습니다.

출력은 버전별 보관하며 파일별 과거 백업 최대 5개만 유지합니다. 삭제 대상은 해당 출력 파일의 전용 backups 패턴뿐입니다. 기존 소스·모델·다른 작업 트리를 수정하거나 지우지 않습니다.

## 실제 데이터 검증 결과와 남은 조건

원본 [Actions 실행 45149583308](https://github.com/kanghr080825-lab/weather-platform/actions/runs/45149583308)의 artifact 14804734453을 내려받아 테스트했습니다. 2026-11-23 00 UTC 사이클 f006, 유효시각 06 UTC, 다운로드 09:43:20.676622 UTC입니다. 원본 16개 메시지 중 동일 APCP 중복을 제거해 14개 필드를 대전 지점에 추출했습니다. `results/decoded_daejeon.csv`와 `results/real_artifact_audit.json`을 확인하세요.

파일의 유효시각은 실제 이용 가능 시각보다 3시간 43분 이상 과거이므로 기본 ±3시간 정책에서는 사용 불가입니다. 현재 수집 스케줄에는 더 가까운/미래 유효시각의 f009/f012 등도 확보할 필요가 있습니다. 수집기와 workflow는 변경하지 않았습니다.

2016–2025 기존 학습기간과 이번 2026 GFS 한 사이클이 겹치지 않고, 같은 기간의 고빈도 30분 타깃·보정된 레이더/위성 숫자 입력도 없습니다. **실자료 GFS 성능 비교는 blocked이고, GFS 결합 모델은 아직 학습·배포되지 않았습니다.** 합성 데이터 테스트는 비교 코드·누수 방지 검증용이며 성능 근거가 아닙니다. 과거 GFS 및 실제 수신시각, 같은 기간 관측·정답을 확보한 후 위 명령으로 재평가해야 합니다.
