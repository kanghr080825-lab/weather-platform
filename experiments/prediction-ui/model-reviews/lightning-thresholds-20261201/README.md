# 낙뢰 주의·위험 문턱 하이퍼파라미터 탐색

30분·1·2·3시간 모두 U-Net 75% + 기존 방식 25%로 고정한다. 모델 재학습이 아니라 확률 판정 문턱을 탐색한다. GPU 실행은 `tune_gpu.py --device cuda`로 CUDA sort/cumsum을 실제 수행하며 GPU가 없으면 중단한다.

## 선정 기준

- 주의: 검증 탐지율(POD) 98% 이상인 후보 중 오경보 비율(FAR) 최소.
- 위험: 검증 탐지율 95% 이상, 주의보다 높은 문턱인 후보 중 FAR 최소.
- 동률은 CSI, 탐지율, 오경보 건수 순서로 해소한다.
- 90·95·97·98·99·100% 탐지 목표별 결과를 `validation_frontier.csv`에 저장한다.
- 고정한 75:25 비율에서 모든 서로 다른 확률값을 조사하는 전수 탐색이다. 임의 확률 구간의 근사 탐색보다 정확하며, 정해진 검증표본·목표 안에서의 최적값이다. 실제 미래 성능을 보장하는 전역 최적 모델이라는 의미는 아니다.

## 자료와 한계

검증은 2025-07-29·08-03, 평가는 08-13·08-25·08-26·08-31이다. 평가일을 문턱 탐색에 사용하지 않는다. 단, 이 평가일은 과거 비교에서 이미 여러 번 확인한 회고적 사례이며 새로운 외부검증이 아니다. 공항 독립검증 결과로 표현하지 않는다. 대상 공항 목록은 변경하지 않는다.

U-Net은 2026-12-01 재학습 가중치다. 이전 원본 Colab 집계표와 다른 버전이다. 30·60·120분은 4시간대 공동학습 체크포인트, 180분은 5시간대 공동학습 체크포인트를 사용한다. 기존 성분은 30·60분 앙상블, 120분 HistGB 시간확장, 180분 재학습 앙상블 비교군이다. 현재 운영에 3시간 헤드가 있다는 뜻은 아니다.

`data/paired_probabilities.csv.gz`는 같은 관측소·기준시각별 두 모델 확률과 관측정답이다. 체크포인트 해시·기존 모델 해시·입력 해시는 `source_identity.json`에 보존한다. 표의 건수는 낙뢰 개수가 아니라 관측소·예측시점 표본이다.

## GPU 실행

Colab 노트북의 GPU 런타임에서 실행한다. 최종 실행기록의 `device: cuda`, GPU 이름, CUDA/Torch 버전과 CPU 독립 검산 결과를 확인한다. 최종 결과에는 `thresholds.json`, `performance.csv`, `validation_frontier.csv`, `validation_curve.csv`, `per_day.csv`, `gpu_execution.json`이 포함된다.

```bash
python tune_gpu.py --input data/paired_probabilities.csv.gz --identity source_identity.json --output results --device cuda
```

## 다음에는 Colab 없이 적용

```python
from apply_thresholds import LightningAlerts
alerts = LightningAlerts('results/thresholds.json')
result = alerts.predict(60, unet_probability, ensemble_probability,
                       checkpoint_sha256=actual_unet_checkpoint_sha256)
```

JSON 문턱을 그대로 읽으므로 재학습·재튜닝·GPU가 필요 없다. 이미 계산한 두 모델 확률을 넣는 경보 단계 판정은 Python 표준 라이브러리만 쓴다. U-Net 자체의 신규 확률 추론에는 저장한 가중치와 동일한 입력 전처리가 필요하며 CPU Torch로 가능하다. 저장된 `.pt`만으로 관측자료 수집과 공항별 입력 연결이 자동 완성되는 것은 아니다.

경보는 `p < 주의` → `경보 기준 미만`, `주의 ≤ p < 위험` → `주의`, `p ≥ 위험` → `위험`이다. 주의 이상 탐지율은 위험을 포함한 누적 성능이다. 문턱 미만을 안전으로 표시하지 않는다. 새 모델 가중치·보정·결합비율을 쓰면 문턱도 다시 검증한다.

이 패키지는 재사용 가능한 실험 자산을 저장하며 운영 경로를 자동 변경하지 않는다.

## 2026-12-01 실제 GPU 실행 결과

Google Colab Tesla T4, PyTorch 2.14.1+cu130 / CUDA 13.0에서 문턱 곡선을 계산했다. 계산 시간 약 1.01초. GPU 곡선의 TP/FP를 CPU 정렬 누적합으로 독립 확인했다. 최종 6개 파일은 Colab 출력 SHA256과 일치하며, 결과 전송 방식은 results/verification.json에 명시했다. 재사용 코드의 평가표본 재생, 8개 혼동행렬, 문턱 경계, 잘못된 확률·모델 해시 거절 검증을 통과했다.

results/csi_thresholds.json은 같은 GPU 검증곡선에서 POD 하한 없이 CSI 최대 문턱을 선택한 별도 비교안이다. 동률은 POD가 높은 순, FAR가 낮은 순, FP가 적은 순, 문턱이 높은 순이다. 기존 주의·위험 문턱을 대체하지 않는다. results/criteria_comparison.csv는 세 기준을 동일 평가표본에서 비교한다. CSI 최대 기준은 오경보를 줄이지만 놓침이 증가했다.

원자료와 모델 가중치는 이 GitHub 폴더에 포함하지 않는다. GPU 재실행에는 승인된 입력 파일과 source_identity.json을 별도로 제공해야 한다. 전체 validation_curve.csv 및 per_day.csv는 로컬 결과에 보존한다. compare_csi.py 재실행 시 전체 검증곡선과 입력자료가 필요하다.

## 위치 평가의 의미

현재 U-Net 출력은 지점별 발생확률이며 낙뢰 예측 위도·경도가 아니다. 정답은 각 지점 반경 50km의 해당 미래 시간구간 발생 여부다. 현재 POD/FAR/CSI를 낙뢰 좌표 오차 성능으로 해석하지 않는다. 관측소 위치를 예측 낙뢰 좌표로 대신하여 거리 오차를 계산해서는 안 된다. 실제 낙뢰와 예측 좌표의 산점도에는 공간 예측 결과와 시간·공간 사건 매칭 규칙이 추가로 필요하다.

