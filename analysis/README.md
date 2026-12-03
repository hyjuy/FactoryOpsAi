# 분석 (analysis)

가상 FAB 구간의 Capacity 계산, Operating Curve, 시뮬레이션 코드. 파라미터는 [`fab_params.yaml`](fab_params.yaml), 값의 근거는 [`docs/FAB_MODEL.md`](../docs/FAB_MODEL.md)에 있다. **모든 값은 초안이며 합성 데이터다.**

## 실행

Python 3.12. 가상환경은 저장소 밖에 만든다.

```bash
python -m venv ../venv-analysis            # 저장소 밖
../venv-analysis/Scripts/pip install -r analysis/requirements.txt   # macOS/Linux: bin/pip
python analysis/run_capacity.py            # 표 출력, analysis/output/ 에 CSV·PNG 저장
pytest analysis                            # 테스트
```

| 파일 | 내용 |
|---|---|
| `params.py` | YAML 읽기, 공정 경로, 가용률 |
| `capacity.py` | 그룹별 가동률, 필요 대수, 병목, 증설 계획 |
| `opcurve.py` | 대기행렬 근사로 사이클 타임과 Operating Curve 계산 |
| `run_capacity.py` | 위 계산을 실행하고 결과 저장 |
| `output/capacity_plan.csv` | 투입량(22~30로트/일)별 그룹 필요 대수와 추가 대수 |
| `output/cycle_time_by_config.csv` | 투입량과 증설 조합별 사이클 타임 근사 |
| `output/operating_curve.png` | Operating Curve |

## 1. Capacity 계산 (시나리오 1)

가동률 u = 하루 필요 가공 시간 ÷ (대수 × 1,440분 × 가용률). 증설 기준은 가동률 90%다 (SMT2020에서 포토 외 툴셋의 최대 가동률이 약 89~90%).

하루 22로트 기준:

| 그룹 | 대수 | 가용률 | 가동률 | 90%에 닿는 투입량 | 100%에 닿는 투입량 |
|---|---|---|---|---|---|
| Clean | 2 | 0.892 | 57.8% (최소 배치로만 돌면 77.1%) | 34.3 | 38.1 |
| Deposition | 4 | 0.856 | 80.3% | 24.7 | 27.4 |
| **Photo** | 4 | 0.869 | **85.7%** | **23.1** | **25.7** |
| Etch | 5 | 0.887 | 77.5% | 25.6 | 28.4 |
| Metrology | 2 | 0.965 | 47.5% | 41.7 | 46.3 |

투입을 늘리면 대수가 모자라는 순서 (`capacity_plan.csv`):

| 하루 투입 | 필요한 증설 (누계) |
|---|---|
| 24로트 | Photo +1 (5대) |
| 25로트 | Photo +1, Deposition +1 |
| 26로트 | Photo +1, Deposition +1, Etch +1 |
| 29로트 | Photo +2, Deposition +1, Etch +1 |

Clean은 배치가 꽉 찬다고 보면 여유가 크지만, 3로트 배치로만 돌면 26로트/일에서 가동률이 90%를 넘는다. 실제 배치 크기는 시뮬레이션(8단계)과 시나리오 5에서 확인한다.

## 2. Operating Curve

![Operating Curve](output/operating_curve.png)

근사 방법 (Hopp & Spearman, *Factory Physics*):

- 그룹마다 G/G/m 대기 시간: CTq = (ca² + ce²)/2 × u^(√(2(m+1))−1) / (m(1−u)) × te
- 유효 처리 시간 te = t0 / A, 처리 시간 변동 ce²에 고장(지수분포 수리)과 PM(고정 시간)을 정지 원인별로 더한다
- 재진입 흐름: 그룹 출발 변동을 linking equation으로 구해 다음 단계의 도착 변동으로 넘기고, 고정점 반복으로 푼다
- Clean 배치: 4로트 배치로 보고, 배치가 모일 때까지의 대기 (k−1)/(2·도착률)을 더한다

결과 (`cycle_time_by_config.csv`, 사이클 타임은 15단계 전체, 순수 가공 시간 930분 = 15.5시간):

| 하루 투입 | 현재 | Photo +1 | Photo +1, Deposition +1 |
|---|---|---|---|
| 22로트 | 39.2h (X-factor 2.53) | 32.0h (2.07) | 27.5h (1.77) |
| 23로트 | 47.3h (3.05) | 35.9h (2.31) | 29.4h (1.90) |
| 24로트 | 62.9h (4.06) | 41.7h (2.69) | 32.1h (2.07) |
| 25로트 | 113.9h (7.35) | 51.9h (3.35) | 35.9h (2.32) |

- 기준점(22로트/일)에서 X-factor 2.5는 SMT2020 dataset 1의 기준 부하 흐름 계수 중앙값 2.63과 비슷한 수준이다.
- 대기가 가장 긴 그룹은 Photo(방문당 약 3.0시간), 그다음 Deposition(약 2.0시간). Deposition은 가동률이 Photo보다 낮지만 MTTR이 길어(7.6시간) 대기가 길다.
- Deposition 대기 2시간은 Clean → Deposition Q-time 4시간의 절반이다. 투입을 늘리면 Q-time 위반이 늘 수 있다 (10단계에서 확인).
- 부하가 낮아도 X-factor가 1까지 내려가지 않는 이유: 정지 시간 때문에 유효 처리 시간이 길어지고(te = t0/A), 배치가 모일 때까지 기다리는 시간이 있기 때문이다.

## 3. 결론: 몇 대, 언제

- **지금(하루 22로트)은 증설이 필요 없다.** 모든 그룹이 가동률 90% 아래다. 다만 Photo는 85.7%로 이미 사이클 타임이 꺾이기 시작하는 구간이다.
- **하루 24로트로 늘리기 전에 Photo 1대를 추가한다.** 추가하지 않으면 사이클 타임이 39시간에서 63시간으로 60% 늘어난다 (추가하면 42시간).
- **25로트 전에 Deposition 1대, 26로트 전에 Etch 1대**를 추가한다.
- 투입을 매달 하루 1로트씩 늘리는 계획이라면 (가정): Photo는 2개월 뒤, Deposition은 3개월 뒤, Etch는 4개월 뒤에 필요하다. 노광기는 발주부터 가동까지 오래 걸리므로(가정: 1년 안팎) 증산이 정해지는 시점에 Photo부터 발주해야 한다.
- 23로트까지는 대수가 충분하지만 사이클 타임이 21% 늘어난다(39.2 → 47.3시간). 사이클 타임 목표가 있다면 그 목표로 증설 시점을 다시 정한다.

## 한계

- 대기행렬 근사식이며 PM을 무작위 정지처럼 다룬다. 실제 PM은 정해진 시간에 하고 로트가 끝난 뒤 시작한다. 8단계 SimPy 시뮬레이션으로 이 근사와 비교한다.
- 반송, 셋업, 재작업, 샘플링 계측은 넣지 않았다 (`docs/FAB_MODEL.md` 7장).
