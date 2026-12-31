# 분석 (analysis)

가상 FAB 구간의 Capacity 계산, Operating Curve, 시뮬레이션 코드. 파라미터는 [`fab_params.yaml`](fab_params.yaml), 값의 근거는 [`docs/FAB_MODEL.md`](../docs/FAB_MODEL.md)에 있다. **모든 값은 초안이며 합성 데이터다.**

## 실행

Python 3.12. 가상환경은 저장소 밖에 만든다.

```bash
python -m venv ../venv-analysis            # 저장소 밖
../venv-analysis/Scripts/pip install -r analysis/requirements.txt   # macOS/Linux: bin/pip
python analysis/run_capacity.py            # 표 출력, analysis/output/ 에 CSV·PNG 저장
python analysis/run_sim.py                 # 시뮬레이션 (약 4분, --quick 이면 짧게)
python analysis/experiments/s1_capacity_sim.py   # 시나리오 1 증설 조합 시뮬레이션 (6개 프로세스로 약 6분)
python analysis/experiments/sensitivity.py       # 민감도 분석 (6개 프로세스로 약 6분)
python analysis/experiments/r3_fdc_bosch.py      # R3-3 실측 BOSCH 식각 데이터 FDC/SPC (약 5초, 원본 필요)
python analysis/compare_server.py                # 설정 비교 화면 http://127.0.0.1:8600 (B08, 끄기 Ctrl+C)
pytest analysis                            # 테스트 (1분 이내)
```

| 파일 | 내용 |
|---|---|
| `params.py` | YAML 읽기, 공정 경로, 가용률 |
| `capacity.py` | 그룹별 가동률, 필요 대수, 병목, 증설 계획 |
| `opcurve.py` | 대기행렬 근사로 사이클 타임과 Operating Curve 계산 |
| `run_capacity.py` | 위 계산을 실행하고 결과 저장 |
| `sim.py` | SimPy 시뮬레이션 (재진입 흐름, 고장, PM, 배치 세정, FIFO, E10 상태 기록) |
| `run_sim.py` | 시뮬레이션 반복 실행, 손계산·근사식과 비교, 결과 저장 |
| `output/capacity_plan.csv` | 투입량(22~30로트/일)별 그룹 필요 대수와 추가 대수 |
| `output/cycle_time_by_config.csv` | 투입량과 증설 조합별 사이클 타임 근사 |
| `output/operating_curve.png` | Operating Curve |
| `output/sim_replications.csv` | 시뮬레이션 반복별 처리량, 사이클 타임, WIP, 가동률, Q-time 위반 |
| `output/sim_validation.csv` | 손계산·근사식과 시뮬레이션(평균 ± 95% 신뢰구간) 비교 |
| `output/sim_operating_curve.csv`, `output/sim_vs_approx.png` | 투입량별 시뮬레이션 사이클 타임과 근사식 비교 |
| `output/e10_state_summary.csv` | 그룹별 SEMI E10 상태 시간 비율 |
| `output/e10_state_log_sample.csv` | 설비 상태 구간 로그 샘플 (warm-up 직후 7일). 전체 로그는 `output/raw/` (커밋 안 함) |
| `experiments/s1_capacity_sim.py` | 시나리오 1: 투입량 × 증설 조합별 시뮬레이션 (약 6분). 결과 `output/s1/` |
| `experiments/sensitivity.py` | 민감도 분석: 가정을 하나씩 바꿔 시나리오 1 결론 확인, 토네이도 차트 (약 6분). 결과 `output/sensitivity/` |
| `experiments/r3_fdc_bosch.py` | R3-3 1부: **실측** BOSCH 식각 데이터(Zenodo 17122442, CC BY 4.0)로 FDC 요약값, SPC 알람 설계, drift, 가상 계측. 원본은 `output/raw/bosch-etch/`에 따로 받는다. 결과 `output/r3_fdc/`, 문서 [`R3_FDC_SPC.md`](../docs/scenarios/R3_FDC_SPC.md) |
| `pipeline/load_wafers.py` | B03: 웨이퍼 실측·예측값과 고친 깊이(E05) 1,872건을 API로 적재하고 원본과 대조. 문서 [`B03_WAFER_RESULTS.md`](../docs/scenarios/B03_WAFER_RESULTS.md) |
| `experiments/b04_check.py` | B04: 이벤트·정지시간·고장 하위 구간을 API에서 다시 읽어 기대값과 대조. 문서 [`B04_EVENTS.md`](../docs/scenarios/B04_EVENTS.md) |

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

결과 (`cycle_time_by_config.csv`, 사이클 타임은 15단계 전체, 순수 가공 시간 930분 = 15.5시간). **이 표는 근사식 값이다. 시뮬레이션보다 약 1.8배 비관적이어서(4장) 결정에는 3장의 시뮬레이션 값을 쓴다.**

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

## 3. 결론: 몇 대, 언제 (사이클 타임은 시뮬레이션 값)

증설 대수와 순서는 1장의 손계산 가동률로 정하고, 사이클 타임과 Q-time 위반은 **시뮬레이션**(`experiments/s1_capacity_sim.py`, 10회 반복 평균 ± 95% CI)으로 본다. 2장의 근사식은 시뮬레이션보다 약 1.8배 비관적이라(4장) 결정에는 쓰지 않고, 곡선 모양과 손계산을 맞춰 보는 검증용으로만 남긴다. 최종 정리와 가격·발주 시점은 [`docs/scenarios/S1_CAPACITY.md`](../docs/scenarios/S1_CAPACITY.md), 가정을 바꿔 본 결과는 [`docs/scenarios/SENSITIVITY.md`](../docs/scenarios/SENSITIVITY.md).

| 하루 투입 | 현재 | Photo +1 | Photo +1, Dep +1 | Photo +1, Dep +1, Etch +1 | 근사식 (현재, 검증용) |
|---|---|---|---|---|---|
| 22 | 22.3 ± 0.7h (Q-time 위반 1.8%) | 20.0 ± 0.2h | 18.8 ± 0.1h | 18.4 ± 0.1h | 39.2h |
| 23 | 25.6 ± 1.5h (3.9%) | 21.6 ± 0.2h (3.5%) | 19.4 ± 0.2h | 18.9 ± 0.2h | 47.3h |
| 24 | 30.7 ± 1.5h (8.6%) | 24.1 ± 0.7h (7.5%) | 20.1 ± 0.3h (0.1%) | 19.2 ± 0.1h | 62.9h |
| 25 | 불안정 (Photo 97%) | 27.4 ± 0.8h (13.4%) | 21.0 ± 0.2h (0.2%) | 19.9 ± 0.3h | 113.9h |
| 26 | 불안정 | 35.4 ± 1.9h (33.3%) | 23.6 ± 0.8h (Etch 91.6%) | 20.6 ± 0.3h | |

- **지금(하루 22로트)은 증설이 필요 없다.** 모든 그룹이 가동률 90% 아래이고, 사이클 타임 22.3시간(X-factor 1.44), Q-time 위반 1.8%다.
- **하루 24로트로 늘리기 전에 Photo 1대를 추가한다.** 추가하지 않으면 사이클 타임이 22.3시간에서 30.7시간으로 38% 늘고(근사식은 60%로 과대평가), 25로트부터는 대기열이 끝없이 늘어난다. 추가하면 24로트에서 6.6 ± 1.5시간 줄어든다.
- **Deposition 1대도 24로트 전에 추가한다 (손계산보다 한 단계 빠름).** 가동률 기준으로는 25로트에 필요하지만, 시뮬레이션에서 24로트의 Clean → Deposition Q-time 위반이 Photo +1만으로는 7.5%다. Deposition +1이면 0.1%로 줄어든다. 위반 허용 기준(가정 5%)을 바꾸면 이 시점이 25로트로 돌아갈 수 있다.
- **26로트 전에 Etch 1대**를 추가한다 (Etch 가동률 91.6%).
- 투입을 매달 하루 1로트씩 늘리는 계획이라면 (가정): Photo·Deposition은 2개월 뒤, Etch는 4개월 뒤에 필요하다. 노광기는 발주부터 가동까지 오래 걸리므로(가정: 1년 안팎) 증산이 정해지는 시점에 Photo부터 발주하고, 들어올 때까지 투입을 23로트 이하로 묶는다.
- 사이클 타임 목표가 X-factor 1.6(24.8시간)이라면 23로트(X-factor 1.65)에서 이미 넘으므로 Photo는 23로트 전에 필요하다.
- **민감도 분석** (`experiments/sensitivity.py`, 가정 7개를 하나씩 바꿔 270회): 결론은 유지된다. 24로트에서 Photo +1의 효과는 14개 경우 모두 0보다 크다. 순서는 Photo 처리 시간이 가정보다 6.3% 넘게 짧을 때만 바뀌고(Deposition이 먼저), MTBF·MTTR은 0.3~3배에서 시점만 옮긴다. Clean을 2로트 배치로 돌리면 Photo 다음 병목이 Clean이 된다.

## 4. SimPy 시뮬레이션과 검증 (시나리오 1·2·3의 기반)

`sim.py`의 규칙 (자세한 내용은 파일 머리 주석):

- 하루 22로트 일정 간격 투입, 15단계 재진입 경로, 그룹마다 대기열 하나와 FIFO
- Clean 배치: 대기 로트가 3개 이상이면 4개까지 묶어 처리
- 고장: 지수분포 고장 간격(가동 시간 기준)과 수리 시간, 가공 중 고장이면 수리 뒤 이어서 가공
- PM: 달력 기준 주간·월간·분기, 진행 중인 가공을 끝낸 뒤 시작, 설비마다 첫 PM 시점을 나눔
- 처리 시간 ±5% 균등분포
- warm-up 30일 제외, 측정 180일, 10회 반복 (시드 1~10), 평균과 95% 신뢰구간 (t 분포)

### 검증: 손계산, Little's Law

| 지표 | 손계산 | 시뮬레이션 (평균 ± 95% CI) |
|---|---|---|
| 처리량 (로트/일) | 22 | 22.02 ± 0.03 |
| Photo 가동률 | 0.857 | 0.859 ± 0.006 |
| Deposition 가동률 | 0.803 | 0.803 ± 0.004 |
| Etch 가동률 | 0.775 | 0.775 ± 0.001 |
| Metrology 가동률 | 0.475 | 0.475 ± 0.000 |
| Clean 가동률 | 0.733 (관측 평균 배치 3.15로트로 계산) | 0.733 ± 0.002 |
| Photo 가용률 | 0.869 | 0.868 ± 0.006 |
| WIP (시간 평균, 로트) | TH × CT = 20.41 ± 0.65 | 20.39 ± 0.65 |

- 가동률과 가용률이 모두 손계산의 신뢰구간 안 또는 0.002 이내로 맞는다. 시뮬레이션이 의도한 부하와 정지 시간을 그대로 만든다는 뜻이다.
- Little's Law(WIP = 처리량 × 사이클 타임)가 0.1% 차이로 성립한다.
- Clean 평균 배치는 3.15로트다. 4로트로 꽉 찬다는 4장 가정(가동률 57.8%)보다 배치가 작아 가동률이 73.3%로 높다. 하루 26로트 근처에서 Clean이 다음 병목이 될 수 있다는 점을 시나리오 5에서 확인할 필요가 있다.

### 사이클 타임: 시뮬레이션 대 근사식

![시뮬레이션과 근사식](output/sim_vs_approx.png)

| 하루 투입 | Photo 가동률 | 시뮬레이션 CT (95% CI, 5회) | 근사식 CT | Q-time 위반 비율 |
|---|---|---|---|---|
| 16 | 62.3% | 18.4 ± 0.1h | 24.4h | 0.1% |
| 20 | 77.9% | 19.7 ± 0.4h | 30.9h | 0.4% |
| 22 | 85.7% | 22.5 ± 0.6h | 39.2h | 2.0% |
| 23 | 89.6% | 24.9 ± 1.9h | 47.3h | 3.4% |
| 24 | 93.5% | 29.6 ± 1.2h | 63.0h | 7.3% |

- 기준(22로트/일) 시뮬레이션 사이클 타임은 22.3 ± 0.7시간, X-factor 1.44 ± 0.05다. 근사식(39.2시간, X-factor 2.53)은 약 1.8배 비관적이다.
- 차이의 주된 원인: 근사식은 고장과 PM을 "로트마다 처리 시간이 늘어나는 것"으로 바꿔 변동(ce²)을 키운다. 실제로는 4대 중 1대가 멈춰도 남은 3대가 처리할 수 있는 여유가 있어(Photo 3대 처리 능력 시간당 2.77로트 > 도착 2.75로트) 대기가 크게 늘지 않는다. 또 PM은 정해진 시각에 나누어 하므로 무작위 정지보다 변동이 작다. PM 변동을 빼고 고장만 넣은 근사식도 27.8시간으로 여전히 높다.
- 모양은 같다. 두 곡선 모두 Photo 가동률 85%를 넘으면 가파르게 오른다. 24로트/일에서 Photo를 늘리지 않으면 시뮬레이션 사이클 타임이 22.5 → 29.6시간(+32%)으로 늘고 Q-time 위반이 2.0% → 7.3%로 늘어난다.

### SEMI E10 상태 기록

설비 상태 변화를 SEMI E10 이름 그대로 기록한다: `Productive`(가공), `Standby`(가공 가능하지만 로트 없음, 배치가 덜 모인 경우 포함), `ScheduledDowntime`(PM), `UnscheduledDowntime`(고장 수리), `Engineering`, `NonScheduled`(기본 모델에서는 0). CSV 열은 `tool_id,group,state,start_time,end_time,duration_h`이고, 설비마다 구간이 빈틈없이 이어진다. 시뮬레이션 시작 시각은 2026-01-01T00:00:00으로 두었다. 이 CSV는 9단계에서 FactoryOps에 기록할 합성 운영 데이터다.

## 한계

- 대기행렬 근사식은 PM을 무작위 정지처럼 다루고 여러 대 설비의 여유를 반영하지 못해 사이클 타임을 크게 잡는다. 위 비교 참고.
- 반송, 셋업, 재작업, 샘플링 계측은 넣지 않았다 (`docs/FAB_MODEL.md` 7장).
