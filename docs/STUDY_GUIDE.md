# FactoryOps AI 기초 학습 가이드

로드맵 2단계(기초 학습)용 문서다. [PLAN.md](PLAN.md)의 가상 FAB과 분석 시나리오(§3)를 이해하고 설명하는 데 필요한 개념만 골라 정리했다.

> 갱신된 계획(PLAN.md 4.2)의 남은 작업에 필요한 공부는 **[2부: STUDY_GUIDE_2.md](STUDY_GUIDE_2.md)**에 그림과 함께 있다 (WPH와 Capa, E10 하위 상태, OEE, PM 기준, OCAP, FDC, 설비 이벤트, 레이아웃, 셋업, move·turn).

**읽는 법**

- 주제마다 **핵심 → 공식 → 이 프로젝트에서 쓰는 곳 → 셀프 체크 → 참고 자료** 순서로 되어 있다.
- 예제의 숫자는 모두 **계산 연습용 가상값**이다. 실제 FAB 값이나 PLAN.md 2장의 확정값이 아니다.
- 공식은 표준적인 교과서 형태로 적었다. SEMI 표준(E10, E79) 원문은 유료라서, 정의의 세부 문구는 원문으로 한 번 더 확인하는 것이 좋다.

## 목차

1. [반도체 8대 공정과 이 FAB이 다루는 범위](#1-반도체-8대-공정과-이-fab이-다루는-범위)
2. [FAB 구조: 베이, OHT, FOUP, 재진입 흐름](#2-fab-구조-베이-oht-foup-재진입-흐름)
3. [WIP, 사이클 타임, 처리량, X-factor, Little's Law](#3-wip-사이클-타임-처리량-x-factor-littles-law)
4. [Capacity와 Operating Curve: 가동률 100% 근처에서 사이클 타임이 폭발하는 이유](#4-capacity와-operating-curve)
5. [설비 상태: SEMI E10 6대 상태, 가용률, MTBF·MTTR, OEE](#5-설비-상태-semi-e10-6대-상태-가용률-mtbfmttr-oee)
6. [Q-time (공정 간 대기 시간 제약)](#6-q-time-공정-간-대기-시간-제약)
7. [배치 설비](#7-배치-설비)
8. [디스패칭 규칙: FIFO, EDD, Critical Ratio](#8-디스패칭-규칙-fifo-edd-critical-ratio)
9. [1~2주 학습 순서 체크리스트](#9-12주-학습-순서-체크리스트)
10. [면접 예상 질문](#10-면접-예상-질문)
11. [참고 자료 모음](#11-참고-자료-모음)

---

## 1. 반도체 8대 공정과 이 FAB이 다루는 범위

### 핵심

반도체는 수백 단계를 거쳐 만들어지는데, 이를 크게 8개로 묶은 것이 "8대 공정"이다. 이 중 웨이퍼 위에 회로를 만드는 부분(전공정, FAB)은 **같은 종류의 공정을 층마다 반복**한다는 점이 중요하다.

| 순서 | 공정 | 한 줄 설명 | 이 가상 FAB |
|---|---|---|---|
| 1 | 웨이퍼 제조 | 실리콘 잉곳을 얇게 잘라 원판(웨이퍼)을 만든다 | 다루지 않음 (투입 전 단계) |
| 2 | 산화 | 웨이퍼 표면에 산화막(SiO₂)을 만들어 보호·절연한다 | 다루지 않음 (증착 그룹에 포함한다고 가정할 수 있음) |
| 3 | 포토 | 감광액을 바르고 빛을 쬐어 회로 패턴을 그린다 | **`Photo`** |
| 4 | 식각 | 패턴대로 필요 없는 막을 깎아낸다 (습식/건식) | **`Etch`** (건식) |
| 5 | 증착·이온주입 | 얇은 막을 입히고, 불순물을 넣어 전기적 성질을 만든다 | **`Deposition`** (CVD). 이온주입은 다루지 않음 |
| 6 | 금속배선 | 소자끼리 전기가 통하도록 금속 선을 만든다 | 다루지 않음 |
| 7 | EDS (Electrical Die Sorting) | 웨이퍼 상태에서 칩마다 전기 검사를 한다 | 다루지 않음 (후속 단계) |
| 8 | 패키징 | 칩을 잘라 외부 환경으로부터 보호하는 포장을 한다 | 다루지 않음 (후공정) |

이 FAB의 나머지 두 그룹은 8대 공정 목록에는 따로 없지만 실제 FAB에서 아주 자주 반복되는 보조 단계다.

- **세정 (`Clean`)**: 공정 사이마다 오염물을 없앤다. 여기서는 여러 로트를 한 번에 처리하는 습식 배치 설비로 둔다.
- **계측 (`Metrology`)**: 막 두께나 선폭이 규격 안에 있는지 측정한다.

> 다섯 설비 그룹의 원리, 공정 변수, 센서, 불량, PM, 유틸리티는 [PROCESS_CARDS.md](PROCESS_CARDS.md)(공정 카드)에 자세히 있다.

> 이 프로젝트의 공정 경로는 `(세정 → 증착 → 포토 → 식각 → 계측) × 3층 = 15단계`다. 실제 FAB의 "한 층을 만드는 패턴 공정 묶음"을 단순화한 것이다. CMP(연마), 이온주입, 금속배선은 빠져 있다는 점을 면접에서 먼저 밝히는 것이 좋다.

### 공식

없음. 대신 "어느 공정이 비싸고 대수가 적은가"를 기억한다. 포토(노광기)는 대당 가격이 가장 비싼 축이라서 보통 대수를 빠듯하게 맞추고, 그 결과 병목이 되기 쉽다. PLAN.md에서 `Photo`를 병목 후보로 둔 이유다.

### 이 프로젝트에서 쓰는 곳

- 로드맵 5단계: 설비 종류를 `Clean`, `Deposition`, `Photo`, `Etch`, `Metrology` 그룹으로 바꾼다.
- 시나리오 1: 그룹별 필요 대수를 계산할 때 그룹 단위로 묶어서 본다.

### 셀프 체크

<details>
<summary>Q1. 이 FAB에서 같은 설비 그룹을 몇 번 방문하나? 그게 왜 중요한가?</summary>

각 그룹을 층마다 한 번씩, 총 3번 방문한다(15단계 ÷ 5그룹). 그룹의 부하는 "투입량 × 방문 횟수 × 방문당 처리 시간"이라서, 방문 횟수를 빼먹으면 부하를 3분의 1로 잘못 계산하게 된다.
</details>

<details>
<summary>Q2. 세정과 계측은 8대 공정에 없는데 왜 모델에 넣었나?</summary>

실제 FAB에서 거의 모든 주요 공정 앞뒤로 반복되는 단계라서 대기 시간과 설비 부하에 큰 영향을 준다. 특히 세정은 배치 설비이고 세정 → 증착 사이에 Q-time 제약이 있어 시나리오 4, 5의 핵심이 된다.
</details>

<details>
<summary>Q3. 포토가 병목 후보인 이유를 한 문장으로?</summary>

장비가 매우 비싸서 대수를 적게 두는데, 모든 층이 반드시 포토를 거치므로 부하는 높고 여유 설비는 적기 때문이다.
</details>

### 참고 자료

- 삼성반도체 뉴스룸, 「반도체 8대 공정」 연재 — [1탄 웨이퍼](https://news.samsungsemiconductor.com/kr/%EB%B0%98%EB%8F%84%EC%B2%B4-8%EB%8C%80-%EA%B3%B5%EC%A0%95-1%ED%83%84-%EB%B0%98%EB%8F%84%EC%B2%B4-%EC%A7%91%EC%A0%81%ED%9A%8C%EB%A1%9C%EC%9D%98-%ED%95%B5%EC%8B%AC%EC%9E%AC%EB%A3%8C-%EC%9B%A8%EC%9D%B4), [2탄 산화](https://news.samsungsemiconductor.com/kr/%EB%B0%98%EB%8F%84%EC%B2%B4-8%EB%8C%80-%EA%B3%B5%EC%A0%95-2%ED%83%84-%EC%9B%A8%EC%9D%B4%ED%8D%BC-%ED%91%9C%EB%A9%B4%EC%9D%84-%EB%B3%B4%ED%98%B8%ED%95%98%EB%8A%94-%EC%82%B0%ED%99%94%EA%B3%B5%EC%A0%95/) (연재의 나머지 편은 같은 사이트에서 검색)
- M. Quirk, J. Serda, *Semiconductor Manufacturing Technology*, Prentice Hall, 2001. 공정별 원리를 더 깊게 볼 때.

---

## 2. FAB 구조: 베이, OHT, FOUP, 재진입 흐름

### 핵심

- **FOUP (Front Opening Unified Pod)**: 300mm 웨이퍼를 담는 밀폐 용기. 보통 25장이 들어가고, FAB에서는 FOUP 하나가 곧 **로트** 하나로 움직인다. 이 프로젝트도 "로트 = 웨이퍼 25장 = FOUP 1개"로 둔다.
- **베이 (Bay)**: 같은 종류의 설비를 한 구역에 모아둔 공간. 예를 들어 포토 베이, 식각 베이. 이런 배치를 기능별 배치(job shop)라고 한다.
- **인터베이 / 인트라베이 반송**: 베이 사이를 오가는 반송(interbay)과 베이 안에서 설비까지 가는 반송(intrabay). 300mm FAB은 사람이 아니라 자동 반송 시스템(AMHS)이 맡는다.
- **OHT (Overhead Hoist Transport)**: 천장 레일을 달리는 반송 차량. FOUP을 들어 올려 설비의 로드 포트에 내려놓는다. 대기 중인 FOUP은 스토커(stocker)나 레일 옆 버퍼에 보관한다.
- **재진입 흐름 (Re-entrant flow)**: 로트가 같은 설비 그룹을 여러 번 다시 방문하는 흐름. 자동차 조립 라인처럼 한 방향으로 흐르지 않기 때문에, 한 설비 앞에 **서로 다른 층(단계)의 로트가 섞여서 줄을 선다.** 그래서 "어떤 로트를 먼저 넣을지(디스패칭)"가 중요한 문제가 된다.

### 공식

반송 자체의 공식보다, 사이클 타임 안에서 반송 시간이 차지하는 위치를 기억한다.

```
로트 한 단계의 시간 = 반송 시간 + 대기 시간 + (배치 대기 시간) + 가공 시간
```

### 이 프로젝트에서 쓰는 곳

- PLAN.md 2장: 베이 사이 반송은 OHT라고 두되 상세 모델링은 후순위다. SimPy 시뮬레이션(로드맵 8단계)에서는 처음에 반송 시간을 0이나 고정값으로 두고, 나중에 필요하면 추가한다.
- 로드맵 5단계: 설비에 베이 정보를 추가한다.
- 시나리오 2(사이클 타임 분해): 15단계가 같은 5개 그룹을 3번씩 돌기 때문에, 단계별 대기를 볼 때 "1층 포토"와 "3층 포토"를 구분해서 기록해야 한다.

### 셀프 체크

<details>
<summary>Q1. 재진입 흐름이 일반 조립 라인(flow line)과 다른 점은?</summary>

조립 라인은 각 설비를 한 번만 지나므로 설비 앞에 같은 단계의 제품만 쌓인다. 재진입 흐름은 같은 설비 그룹을 여러 번 방문하므로 한 큐에 서로 다른 단계의 로트가 섞인다. 그래서 큐 우선순위 규칙이 처리량과 사이클 타임에 영향을 주고, 부하 계산에 방문 횟수를 곱해야 한다.
</details>

<details>
<summary>Q2. OHT 반송을 시뮬레이션에서 생략하면 결과가 어떻게 치우치나?</summary>

반송 시간과 반송 대기(차량 부족, 정체)가 빠지므로 사이클 타임을 실제보다 짧게 추정한다. 반송 차량이 병목이 되는 상황도 볼 수 없다. 따라서 "반송은 생략했다"는 가정을 결과와 함께 적어야 한다.
</details>

<details>
<summary>Q3. 왜 로트를 FOUP 1개(25장)로 두나?</summary>

300mm FAB에서 FOUP이 반송과 설비 투입의 기본 단위라서 로트 단위로 추적하는 것이 실제 운영과 가깝다. 계산도 단순해진다.
</details>

### 참고 자료

- G. K. Agrawal, S. S. Heragu, "A Survey of Automated Material Handling Systems in 300-mm Semiconductor Fabs," *IEEE Transactions on Semiconductor Manufacturing*, 19(1), 112–120, 2006. [doi:10.1109/TSM.2005.863217](https://doi.org/10.1109/TSM.2005.863217)
- L. Mönch, J. W. Fowler, S. J. Mason, *Production Planning and Control for Semiconductor Wafer Fabrication Facilities*, Springer, 2013. 1~2장에 FAB 구조와 재진입 흐름 설명.

---

## 3. WIP, 사이클 타임, 처리량, X-factor, Little's Law

### 핵심

| 용어 | 뜻 | 단위 예 |
|---|---|---|
| WIP (재공) | 투입됐지만 아직 완료되지 않은 로트 수 | 로트 |
| 사이클 타임 (CT) | 로트가 투입부터 완료까지 FAB에 머문 시간 | 시간, 일 |
| 처리량 (TH, Throughput) | 단위 시간당 완료되는 로트 수 | 로트/일 |
| 순수 가공 시간 (RPT, Raw Process Time) | 대기 없이 가공만 했을 때 걸리는 시간 | 시간 |
| X-factor | 사이클 타임이 순수 가공 시간의 몇 배인가 | 배 (단위 없음) |

**Little's Law**는 이 셋을 묶는 관계다. 시스템이 길게 보면 안정적일 때(투입과 완료가 균형), 평균 재공 = 평균 처리량 × 평균 사이클 타임이 성립한다. 도착 분포나 처리 순서와 상관없이 성립한다는 점이 강력하다.

### 공식

```
WIP = TH × CT                (Little's Law)
X-factor = CT / RPT
대기 시간 = CT − RPT (반송 시간을 따로 보면 CT − RPT − 반송 시간)
```

**계산 예 (가상값)**

- 하루 24로트가 완료되고(TH = 24 로트/일), 평균 사이클 타임이 5일이면 → WIP = 24 × 5 = **120 로트**.
- 반대로 재공을 세어 보니 120로트이고 처리량이 하루 24로트라면 → CT = 120 / 24 = **5일**. 사이클 타임을 직접 재지 않아도 추정할 수 있다.
- 15단계의 순수 가공 시간 합이 30시간이고 CT가 5일(120시간)이면 → X-factor = 120 / 30 = **4**. 즉 FAB에 머무는 시간의 4분의 3(90시간)은 기다리는 시간이다.

### 이 프로젝트에서 쓰는 곳

- 시나리오 2: 시뮬레이션 결과로 X-factor와 단계별 대기 시간을 계산하고, 가장 대기가 긴 단계를 찾는다.
- PLAN.md §3 검증 원칙 2: 시뮬레이션에서 따로 기록한 평균 WIP, TH, CT가 `WIP ≈ TH × CT`를 만족하는지 확인한다. 크게 어긋나면 기록 방식(예: warm-up 구간 포함, 미완료 로트 누락)에 버그가 있다는 신호다.

### 셀프 체크

<details>
<summary>Q1. 처리량을 그대로 두고 WIP를 절반으로 줄이면 사이클 타임은?</summary>

Little's Law에 따라 CT = WIP / TH 이므로 사이클 타임도 절반이 된다. (단, 줄인 WIP로도 병목 설비가 굶지 않아 처리량이 유지된다는 전제가 필요하다.)
</details>

<details>
<summary>Q2. 시뮬레이션 결과가 평균 WIP 150, TH 24 로트/일, CT 5일로 나왔다. 무엇을 의심해야 하나?</summary>

24 × 5 = 120 이므로 WIP 150과 맞지 않는다. warm-up 구간이 섞였거나, 측정 기간 끝에 아직 완료되지 않은 로트가 CT 평균에서 빠졌거나(긴 CT가 누락되어 CT가 작게 나옴), 시스템이 안정 상태가 아니라 WIP가 계속 쌓이는 중일 수 있다.
</details>

<details>
<summary>Q3. X-factor가 1에 가까우면 좋은 FAB인가?</summary>

사이클 타임 관점에서는 빠르지만, 보통 설비 가동률이 낮아(대기가 거의 없을 만큼 여유가 많아) 비싼 설비를 덜 쓰고 있다는 뜻이기도 하다. 사이클 타임과 가동률(비용)은 맞바꾸는 관계라서 "적정 X-factor"를 목표로 정하는 것이 일반적이다.
</details>

### 참고 자료

- J. D. C. Little, "A Proof for the Queuing Formula: L = λW," *Operations Research*, 9(3), 383–387, 1961. [doi:10.1287/opre.9.3.383](https://doi.org/10.1287/opre.9.3.383)
- J. D. C. Little, "Little's Law as Viewed on Its 50th Anniversary," *Operations Research*, 59(3), 536–549, 2011. [doi:10.1287/opre.1110.0940](https://doi.org/10.1287/opre.1110.0940) — 실무 적용과 주의점이 읽기 쉽게 정리됨.
- W. J. Hopp, M. L. Spearman, *Factory Physics*, 3rd ed., McGraw-Hill 2008 (Waveland Press 재발행 2011). 7장 "Basic Factory Dynamics" (WIP, CT, TH, Little's Law).

---

## 4. Capacity와 Operating Curve

### 핵심

- **가동률 (Utilization, u)**: 설비가 일할 수 있는 시간 중 실제로 일한 비율. `u = 들어오는 일의 양 / 처리할 수 있는 양`.
- `u ≥ 1` 이면 들어오는 일이 처리 능력보다 많아서 큐가 끝없이 늘어난다. 시뮬레이션에서는 WIP가 계속 증가하는 모습으로 나타난다.
- `u < 1` 이어도 **변동성**(도착 간격이 들쭉날쭉, 가공 시간이 들쭉날쭉, 고장)이 있으면 줄이 생긴다. 그리고 u가 1에 가까워질수록 대기 시간은 직선이 아니라 **`u / (1 − u)` 꼴로 급격히** 늘어난다.
- **Operating Curve**: 가로축 가동률(또는 처리량), 세로축 X-factor(또는 사이클 타임)인 그래프. 왼쪽에서는 완만하다가 오른쪽 끝에서 하늘로 치솟는 모양이다. "사이클 타임 목표를 지키려면 가동률을 어디까지 올릴 수 있나"를 보여준다.

### 공식

**그룹별 필요 대수 (손계산)**

```
그룹 부하(시간/일) = 하루 투입 로트 × 로트당 방문 횟수 × 방문당 처리 시간
대당 가용 시간(시간/일) = 24 × 가용률
필요 대수 = ceil( 그룹 부하 / (대당 가용 시간 × 목표 가동률) )
그룹 가동률 = 그룹 부하 / (대수 × 대당 가용 시간)
```

**Kingman 근사식 (VUT 식, 단일 설비 G/G/1)**

```
평균 대기 시간 ≈ V × U × T
  V = (ca² + ce²) / 2      ← 변동성: 도착 간격과 가공 시간의 변동계수(CV) 제곱 평균
  U = u / (1 − u)          ← 가동률
  T = te                   ← 평균 유효 가공 시간 (고장·셋업 포함)
```

설비가 m대 병렬인 그룹에는 Hopp & Spearman이 소개한 근사식을 쓴다.

```
평균 대기 시간 ≈ ((ca² + ce²) / 2) × ( u^(√(2(m+1)) − 1) / (m(1 − u)) ) × te
```

**계산 예 (가상값)**

포토 그룹: 하루 24로트 투입, 로트당 3번 방문, 방문당 1시간, 가용률 90%, 목표 가동률 85%.

- 그룹 부하 = 24 × 3 × 1 = 72 시간/일
- 대당 가용 시간 = 24 × 0.9 = 21.6 시간/일
- 필요 대수 = ceil(72 / (21.6 × 0.85)) = ceil(72 / 18.36) = ceil(3.92) = **4대** → 이때 가동률 = 72 / (4 × 21.6) ≈ **83%**
- 3대라면 가동률 = 72 / 64.8 ≈ **111%** → 감당 불가, WIP가 끝없이 쌓임

`U = u / (1 − u)` 값만 보면 폭발 모양이 바로 보인다 (V = 1, te = 1시간인 단일 설비 기준 대기 시간과 같다).

| 가동률 u | 0.50 | 0.80 | 0.90 | 0.95 | 0.99 |
|---|---|---|---|---|---|
| u / (1 − u) | 1 | 4 | 9 | 19 | 99 |

가동률을 90%에서 95%로 5%p 올리면 대기 시간은 약 2배가 된다. 그래서 FAB은 비싼 설비라도 100% 가까이 돌리지 않고, 사이클 타임 목표에 맞는 가동률에서 멈춘다.

### 이 프로젝트에서 쓰는 곳

- 시나리오 1 (로드맵 4단계): 투입량을 단계적으로 늘리며 그룹별 가동률을 계산하고, 가장 먼저 목표 가동률을 넘는 그룹(병목)과 필요한 증설 대수를 구한다. Kingman 근사식으로 Operating Curve를 그려 "증설하지 않으면 사이클 타임이 얼마나 되나"에 답한다.
- PLAN.md §3 검증 원칙 2: 시뮬레이션 결과의 그룹별 가동률이 손계산과 맞는지, 투입량을 늘렸을 때 Operating Curve 모양(오른쪽 끝 급상승)이 나오는지 확인한다.

### 셀프 체크

<details>
<summary>Q1. 가동률이 80%에서 90%로 오르면, 다른 조건이 같을 때 Kingman 식의 대기 시간은 몇 배가 되나?</summary>

u/(1−u)가 4에서 9로 바뀌므로 약 2.25배다.
</details>

<details>
<summary>Q2. 설비를 더 사지 않고 Operating Curve를 아래로(같은 가동률에서 더 짧은 사이클 타임) 내리는 방법은?</summary>

V를 줄이면 된다. 투입을 일정하게 하기(ca 감소), 고장 빈도·수리 시간과 PM 일정 개선(ce 감소, 특히 길고 드문 정지를 짧고 잦은 정지로 바꾸기), 배치 크기 조정, 가공 시간 산포 줄이기 등이다. 시나리오 3, 5가 여기에 해당한다.
</details>

<details>
<summary>Q3. 필요 대수 계산에서 목표 가동률을 100%로 두면 안 되는 이유는?</summary>

u → 1 에서 대기 시간이 발산하고, 고장·PM 같은 변동성을 흡수할 여유가 없기 때문이다. 손계산은 평균만 보므로, 여유분(목표 가동률 < 100%)으로 변동성을 반영한다.
</details>

### 참고 자료

- W. J. Hopp, M. L. Spearman, *Factory Physics*, 3rd ed. 8장 "Variability Basics", 9장 "The Corrupting Influence of Variability" (VUT 식, G/G/m 근사, 고장이 변동성에 주는 영향).
- J. F. C. Kingman, "The single server queue in heavy traffic," *Mathematical Proceedings of the Cambridge Philosophical Society*, 57(4), 902–904, 1961. [doi:10.1017/S0305004100036094](https://doi.org/10.1017/S0305004100036094)
- S. S. Aurand, P. J. Miller, "The operating curve: a method to measure and benchmark manufacturing line productivity," *IEEE/SEMI Advanced Semiconductor Manufacturing Conference (ASMC)*, 391–397, 1997. FAB에서 Operating Curve를 실제로 쓴 사례(IBM).

---

## 5. 설비 상태: SEMI E10 6대 상태, 가용률, MTBF·MTTR, OEE

### 핵심

SEMI E10은 반도체 설비의 시간을 **6개 기본 상태** 중 하나로 빠짐없이 나눠 기록하도록 정의한 표준이다. 같은 기준으로 기록해야 설비사와 FAB, FAB끼리 가용률을 비교할 수 있다. 로드맵 6단계에서 이 상태로 설비 시간을 기록한다.

| 상태 (코드 이름 예) | 뜻 | 예 |
|---|---|---|
| `Productive` | 제품 웨이퍼를 실제로 가공 중 | 로트 가공 |
| `Standby` | 가공할 수 있는데 일이 없거나 작업자·재료를 기다림 | 큐가 비어 있음 |
| `Engineering` | 가동은 되지만 공정 개발·실험용으로 씀 | 레시피 실험 |
| `ScheduledDowntime` | 계획된 정지 | PM, 정기 교체, 모니터 웨이퍼 측정 |
| `UnscheduledDowntime` | 계획에 없던 정지 | 고장과 수리, 고장 후 재검증 |
| `NonScheduled` | 가동 계획 자체가 없는 시간 | 휴일 미가동, 설치 중 |

상태는 다음처럼 묶인다.

```
총 시간 (Total time)
├─ 비계획 시간 (NonScheduled)
└─ 운영 시간 (Operations time)
   ├─ 정지 시간 (Downtime) = ScheduledDowntime + UnscheduledDowntime
   └─ 가동 가능 시간 (Equipment uptime) = Productive + Standby + Engineering
```

**MTBF / MTTR**: 얼마나 자주 고장 나고(MTBF), 한 번 고장 나면 얼마나 오래 서 있나(MTTR).

**OEE (Overall Equipment Effectiveness)**: 설비가 이상적으로 낼 수 있는 생산량 대비 실제로 낸 좋은 제품의 비율. 일반 제조업에서는 Nakajima의 TPM에서 나온 `가용률 × 성능 × 품질` 형태를 쓰고, 반도체에서는 SEMI E79가 E10의 상태 시간을 바탕으로 정의한다. **E10은 "시간이 어느 상태에 있었나"**, **OEE는 "그 시간 동안 얼마나 효율적으로 좋은 제품을 만들었나"**라고 구분하면 된다.

### 공식

```
가동 가능 시간(uptime) = Productive + Standby + Engineering
운영 시간 = 총 시간 − NonScheduled

운영 가용률 (Operational uptime) = uptime / 운영 시간
총 가용률 (Total uptime)          = uptime / 총 시간
운영 가동률 (Operational utilization) = Productive / 운영 시간
총 가동률 (Total utilization)          = Productive / 총 시간

MTBF = 가동 시간 / 고장 횟수       (E10은 Productive 시간 기준 MTBFp를 정의)
MTTR = 총 수리 시간 / 고장 횟수
고유 가용률 (고장만 고려) A = MTBF / (MTBF + MTTR)

OEE (일반형) = 가용률 × 성능(속도) × 품질(양품률)
```

E10/E79 원문은 유료다. 위 식은 표준의 구조를 요약한 것이므로, 분모(총 시간 vs 운영 시간)나 MTBF의 기준 시간처럼 세부 정의는 원문이나 SEMI 공개 웨비나로 확인한다.

**계산 예 (가상값)**: 일주일(168시간) 동안 어떤 식각 설비가 Productive 110, Standby 20, Engineering 4, ScheduledDowntime 16(PM), UnscheduledDowntime 10(고장 2회), NonScheduled 8시간이었다.

- 운영 시간 = 168 − 8 = 160시간, uptime = 110 + 20 + 4 = 134시간
- 운영 가용률 = 134 / 160 ≈ **83.8%**, 운영 가동률 = 110 / 160 ≈ **68.8%**
- MTBF(Productive 기준) = 110 / 2 = **55시간**, MTTR = 10 / 2 = **5시간**
- 고장만 본 고유 가용률 = 55 / (55 + 5) ≈ **91.7%** (PM 정지는 반영 안 됨)

### 이 프로젝트에서 쓰는 곳

- 로드맵 6, 7단계: FactoryOps에 설비 상태 변경을 E10 6대 상태로 기록하고, 고장·PM 기록에서 MTBF·MTTR을 계산한다.
- 시나리오 3: 그룹별 상태 시간 비율, 가용률, 정지 원인 파레토를 만들고, PM 일정을 바꾸는 시뮬레이션으로 재공 변화를 본다.
- 시나리오 1: 필요 대수 계산의 "가용률"에 여기서 구한 값을 넣는다.
- PLAN.md 2장 "그룹별 MTBF·MTTR, PM 주기와 소요 시간"이 이 개념의 입력값이다.

### 셀프 체크

<details>
<summary>Q1. 큐가 비어서 놀고 있는 설비는 어느 상태인가? 가용률을 낮추나?</summary>

`Standby`다. Standby는 uptime에 포함되므로 가용률은 낮추지 않지만 가동률(Productive 비율)은 낮춘다. 가용률이 높은데 가동률이 낮으면 설비 문제가 아니라 일이 안 들어오는 것(상류 병목, 투입 부족)이다.
</details>

<details>
<summary>Q2. 가용률은 같은데 (MTBF 100h, MTTR 5h)와 (MTBF 1000h, MTTR 50h) 중 사이클 타임에 더 나쁜 것은?</summary>

둘 다 고유 가용률은 100/105 ≈ 95.2%로 같지만, 길고 드문 정지(MTTR 50h)가 더 나쁘다. 한 번 서면 큐가 오래 쌓여 가공 시간 변동성(ce²)이 커지기 때문이다. Factory Physics의 VUT 식에서 고장이 ce²를 키우는 정도는 MTTR에 비례한다.
</details>

<details>
<summary>Q3. PM은 어느 상태이고, PM을 자주 하면 무조건 손해인가?</summary>

`ScheduledDowntime`이다. PM 시간은 가용률을 낮추지만, 고장(`UnscheduledDowntime`)을 줄이고 정지를 예측 가능하게 만들어 변동성을 줄일 수 있다. 또 PM을 부하가 낮은 시간이나 병목이 아닌 설비 위주로 배치하면 처리량 손실을 줄일 수 있다. 시나리오 3이 이 균형점을 찾는 분석이다.
</details>

### 참고 자료

- SEMI E10, *Specification for Definition and Measurement of Equipment Reliability, Availability, and Maintainability (RAM) and Utilization*. [SEMI Store](https://store-us.semi.org/products/e01000-semi-e10-specification-for-definition-and-measurement-of-equipment-reliability-availability-and-maintainability-ram-and-utilization) (유료), [SEMI의 E10 개정 소개](https://www.semi.org/en/update-semi-e10-and-future-semi-equipment-performance-and-productivity-standards)
- SEMI E79, *Specification for Definition and Measurement of Equipment Productivity* (OEE). [SEMI 설비 성능 지표 소개 페이지](https://semi.org/en/products-services/standards/step/equipment-performance-metrics)
- S. Nakajima, *Introduction to TPM: Total Productive Maintenance*, Productivity Press, 1988. 일반 제조업 OEE와 6대 로스의 출처.

---

## 6. Q-time (공정 간 대기 시간 제약)

### 핵심

어떤 공정이 끝난 뒤 **정해진 시간 안에** 다음 공정을 시작해야 하는 제약이다. 예를 들어 세정 직후의 깨끗한 표면은 시간이 지나면 다시 산화되거나 오염되므로, 세정 → 증착 사이를 일정 시간 안에 끝내야 한다. 넘기면 재작업(다시 세정)이나 폐기가 발생한다. 논문에서는 critical queue time(CQT), time constraint, time window라고도 부른다.

어려운 점은 **나중 공정이 막혀 있으면 앞 공정을 일찍 끝내 봐야 소용없다**는 것이다. 그래서 보통 "다음 설비가 받아줄 수 있을 때만 앞 공정에 투입한다"는 식의 **투입 통제(gating)**를 쓴다. 대신 앞 설비가 놀 수 있어 처리량과 맞바꾸게 된다.

### 공식

```
Q-time 경과 = 다음 공정 시작 시각 − 앞 공정 종료 시각
위반 = Q-time 경과 > 허용 Q-time
남은 여유(slack) = 허용 Q-time − (현재 시각 − 앞 공정 종료 시각)
```

### 이 프로젝트에서 쓰는 곳

- PLAN.md 2장: `Q-time 제약 (세정 → 증착)` 값을 정한다. 세정이 배치 설비라서 한 번에 여러 로트가 끝나 증착 앞에 몰리는 것이 위반의 주요 원인이 될 수 있다.
- 시나리오 4 (로드맵 10단계): 디스패칭 규칙별 Q-time 위반 건수와 처리량을 비교한다. 비교 후보로 "증착 큐 길이가 일정 이하일 때만 세정 투입" 같은 간단한 gating 규칙을 추가해 볼 수 있다.

### 셀프 체크

<details>
<summary>Q1. 세정 → 증착 Q-time이 4시간인데 증착 앞 큐에 평균 5시간 대기가 생긴다면?</summary>

평균만으로도 위반이 기본이 되는 상황이다. 증착 그룹 능력을 늘리거나(증설, 가용률 개선), 세정 투입을 증착 상황에 맞춰 통제하거나, 증착 큐에서 Q-time 여유가 적은 로트를 먼저 처리해야 한다.
</details>

<details>
<summary>Q2. Q-time 위반을 0으로 만드는 가장 쉬운 방법과 그 대가는?</summary>

세정 투입을 극도로 보수적으로 통제(증착 설비가 비어 있을 때만 투입)하면 위반은 거의 사라지지만, 세정 설비가 놀고 배치가 덜 찬 채 돌아 처리량이 떨어지고 세정 앞 대기가 늘어난다. 그래서 위반 건수와 처리량을 함께 보고해야 한다.
</details>

<details>
<summary>Q3. 배치 설비 뒤에 Q-time이 걸리면 왜 더 어렵나?</summary>

배치가 끝나면 여러 로트가 동시에 Q-time 시계를 시작하므로, 다음 설비 앞에 한꺼번에 몰려 일부 로트의 대기가 길어진다.
</details>

### 참고 자료

- D. Kopp, M. Hassoun, A. Kalir, L. Mönch, "Integrating Critical Queue Time Constraints into SMT2020 Simulation Models," *Proceedings of the 2020 Winter Simulation Conference*, 2020. [PDF](https://informs-sim.org/wsc20papers/194.pdf)
- L. Mönch, J. W. Fowler, S. Dauzère-Pérès, S. J. Mason, O. Rose, "A survey of problems, solution techniques, and future challenges in scheduling semiconductor manufacturing operations," *Journal of Scheduling*, 14(6), 583–599, 2011. [doi:10.1007/s10951-010-0222-9](https://doi.org/10.1007/s10951-010-0222-9)

---

## 7. 배치 설비

### 핵심

배치 설비는 **여러 로트를 한 번에** 처리한다(습식 세정조, 확산로 등). 한 번 돌리는 데 걸리는 시간이 로트 수와 거의 무관하므로, 꽉 채워 돌릴수록 처리 능력이 커진다. 하지만 꽉 찰 때까지 기다리면 **배치를 채우는 대기 시간**이 생긴다.

- **최대 배치 크기 (k_max)**: 한 번에 넣을 수 있는 최대 로트 수
- **최소 배치 크기 (k_min)**: 이만큼 모이기 전에는 돌리지 않는다는 운영 규칙. k_min = 1이면 "있는 만큼 바로 돌린다(greedy)".

### 공식

```
배치 설비 처리 능력(로트/시간) = 배치 크기 k / 배치 처리 시간 t_b
가동률 u = 도착률 r_a × t_b / (k × 대수)          (k로트를 꽉 채워 돌린다고 가정)
배치 채우기 평균 대기 ≈ (k − 1) / (2 × r_a)       (로트가 일정 간격으로 도착하고 k개를 채워 돌릴 때)
```

**계산 예 (가상값)**: 세정 그룹에 로트가 시간당 3개 도착(r_a = 3), 배치 처리 시간 1시간, 설비 1대.

- k = 2 → 가동률 = 3 × 1 / 2 = **150%** (감당 불가)
- k = 4 → 가동률 = 3 / 4 = **75%**, 배치 채우기 대기 ≈ 3 / 6 = **0.5시간**
- k = 6 → 가동률 = 3 / 6 = **50%**, 배치 채우기 대기 ≈ 5 / 6 ≈ **0.83시간**

배치를 키우면 가동률(큐 대기)은 줄지만 배치 채우기 대기는 늘어난다. 이 둘의 합이 가장 작은 지점이 시나리오 5가 찾는 균형점이다.

### 이 프로젝트에서 쓰는 곳

- PLAN.md 2장: `Clean` 그룹은 배치 설비다.
- 시나리오 5 (선택): 최소 배치 크기를 바꿔 가며 처리량과 대기 시간을 비교한다.
- 시나리오 4와 연결: 배치가 끝나면 여러 로트가 한꺼번에 증착 Q-time을 시작한다.

### 셀프 체크

<details>
<summary>Q1. 부하가 낮은 밤 시간에 최소 배치 크기를 크게 두면 어떤 문제가 생기나?</summary>

로트가 천천히 들어오므로 배치가 찰 때까지 오래 기다린다. 부하가 낮을 때는 작은 배치로 바로 돌리는 편이 사이클 타임에 유리하다. 그래서 고정 k_min보다 큐 길이나 대기 시간에 따라 바뀌는 규칙이 자주 쓰인다.
</details>

<details>
<summary>Q2. 배치 설비 가동률을 계산할 때 단일 설비와 다른 점은?</summary>

처리 능력이 배치 크기에 비례하므로, 실제로 몇 로트씩 채워 돌리는지(평균 배치 크기)에 따라 가동률이 달라진다. 반쯤 찬 배치로 자주 돌리면 같은 부하에서도 가동률이 높아진다.
</details>

<details>
<summary>Q3. 배치 설비가 뒤의 단일 설비(증착)에 주는 영향은?</summary>

로트를 몰아서 내보내므로 증착 앞 도착이 들쭉날쭉해진다(ca² 증가). Kingman 식의 V가 커져 증착 대기와 Q-time 위반이 늘 수 있다.
</details>

### 참고 자료

- W. J. Hopp, M. L. Spearman, *Factory Physics*, 3rd ed. 9장의 배치(process batching) 부분 — 배치 채우기 대기 식의 출처.
- M. Mathirajan, A. I. Sivakumar, "A literature review, classification and simple meta-analysis on scheduling of batch processors in semiconductor," *International Journal of Advanced Manufacturing Technology*, 29, 990–1001, 2006. [doi:10.1007/s00170-005-2585-1](https://doi.org/10.1007/s00170-005-2585-1)

---

## 8. 디스패칭 규칙: FIFO, EDD, Critical Ratio

### 핵심

설비 하나가 비었을 때 **큐에 있는 여러 로트 중 무엇을 먼저 넣을지** 정하는 규칙이다. 재진입 흐름 때문에 큐에 여러 단계의 로트가 섞여 있어서 규칙에 따라 결과가 꽤 달라진다. 실제 FAB은 여러 규칙을 섞은 복합 규칙을 쓰지만, 이 프로젝트는 대표 규칙 몇 개를 비교한다.

| 규칙 | 우선순위 | 장점 | 약점 |
|---|---|---|---|
| FIFO | 큐에 먼저 온 로트 | 단순, 사이클 타임 산포가 작음 | 납기와 Q-time을 모름 |
| EDD (Earliest Due Date, 납기 우선) | 납기가 가장 빠른 로트 | 납기 지연을 줄임 | 남은 작업량을 모름 |
| CR (Critical Ratio) | 납기 대비 남은 작업이 가장 빡빡한 로트 | 납기와 남은 작업을 함께 봄 | 남은 시간 추정이 틀리면 흔들림 |

### 공식

```
CR = (납기 − 현재 시각) / 남은 작업 시간
     CR < 1 : 이대로면 늦음 (먼저 처리)
     CR = 1 : 딱 맞음
     CR > 1 : 여유 있음
남은 작업 시간 = 남은 단계의 가공 시간 합 (또는 X-factor를 곱한 예상 남은 사이클 타임)
```

Q-time을 고려하려면 Q-time이 걸린 로트의 남은 여유(6장의 slack)가 작은 순서로 먼저 처리하는 규칙을 추가로 비교할 수 있다.

### 이 프로젝트에서 쓰는 곳

- 시나리오 4 (로드맵 10단계): 같은 투입 조건에서 규칙만 바꿔 여러 번 시뮬레이션하고, 규칙별 Q-time 위반 건수, 처리량, 평균·분산 사이클 타임, 납기 지연을 신뢰구간과 함께 비교한다(PLAN.md §3 검증 원칙 3).
- 로트별 납기는 시뮬레이션 입력으로 정해야 한다(예: 투입 시각 + 목표 X-factor × RPT). 이 값도 가정값이므로 근거를 적는다.

### 셀프 체크

<details>
<summary>Q1. 납기가 같은 두 로트 A(남은 작업 10시간), B(남은 작업 40시간), 남은 시간이 모두 50시간이다. CR 기준으로 무엇을 먼저?</summary>

CR(A) = 50/10 = 5, CR(B) = 50/40 = 1.25. CR이 작은 B를 먼저 처리한다. EDD라면 납기가 같아 구분이 안 된다.
</details>

<details>
<summary>Q2. 디스패칭 규칙만 바꿔서 병목 설비의 처리량을 늘릴 수 있나?</summary>

병목의 처리 능력 자체는 바뀌지 않으므로 장기 처리량을 크게 늘리기는 어렵다. 다만 병목이 굶지 않게 하거나(병목 앞 WIP 유지), Q-time 위반에 따른 재작업을 줄이거나, 배치를 더 잘 채우면 실질 처리량 손실은 줄일 수 있다. 규칙의 효과는 주로 사이클 타임 분포, 납기, Q-time 위반에서 나타난다.
</details>

<details>
<summary>Q3. 규칙 비교 시뮬레이션에서 공정한 비교를 위해 맞춰야 할 것은?</summary>

같은 투입 계획, 같은 고장·PM 난수(공통 난수), 같은 warm-up 제외 구간과 실행 길이, 충분한 반복 횟수로 신뢰구간을 구하는 것.
</details>

### 참고 자료

- L. Mönch 외, "A survey of problems, solution techniques, and future challenges in scheduling semiconductor manufacturing operations," *Journal of Scheduling*, 2011 (6장 참고 자료와 같음). 디스패칭 규칙 개관.
- L. Mönch, J. W. Fowler, S. J. Mason, *Production Planning and Control for Semiconductor Wafer Fabrication Facilities*, Springer, 2013. 디스패칭 규칙과 FAB 시뮬레이션.
- D. Kopp, M. Hassoun, A. Kalir, L. Mönch, "SMT2020—A Semiconductor Manufacturing Testbed," *IEEE Transactions on Semiconductor Manufacturing*, 33(4), 2020. [doi:10.1109/TSM.2020.3001933](https://doi.org/10.1109/TSM.2020.3001933) — 공개 FAB 시뮬레이션 데이터셋. MIMAC(SEMATECH, 1995)의 확장. PLAN.md 2장 숫자를 정할 때도 참고.

---

## 9. 1~2주 학습 순서 체크리스트

하루 1~2시간 기준. 각 항목을 끝내면 셀프 체크 질문에 답을 보지 않고 말로 설명해 본다.

**1주차: 개념과 손계산**

- [ ] 1일: 8대 공정 연재 훑어보기, 1장 표를 보지 않고 다시 그려 보기 (이 FAB이 다루는 공정 표시)
- [ ] 2일: 2장 FAB 구조. FOUP, 베이, OHT, 재진입 흐름을 그림 한 장으로 그리기
- [ ] 3일: 3장 Little's Law. 예제 숫자를 바꿔 WIP·TH·CT 세 방향 계산 연습. Little(2011) 앞부분 읽기
- [ ] 4일: 4장 필요 대수 손계산. PLAN.md 2장 숫자가 정해지기 전이라도 가상값으로 5개 그룹 계산표 만들어 보기
- [ ] 5일: 4장 Kingman 식. 엑셀이나 Python으로 u = 0.5~0.98 Operating Curve 그려 보기 (로드맵 4단계 준비)
- [ ] 6~7일: Factory Physics 7~8장 읽기, 1주차 셀프 체크 다시 풀기

**2주차: 설비 상태와 운영 규칙**

- [ ] 8일: 5장 E10 6대 상태. 하루 동안의 가상 설비 상태 기록을 만들어 가용률·가동률·MTBF·MTTR 계산
- [ ] 9일: 5장 OEE와 E10의 차이 정리. SEMI 공개 자료로 E10/E79 정의 확인
- [ ] 10일: 6장 Q-time. Kopp 외(2020) WSC 논문 초록·서론 읽기
- [ ] 11일: 7장 배치 설비. 배치 크기별 가동률·배치 채우기 대기 표 만들기
- [ ] 12일: 8장 디스패칭. 작은 큐(로트 5개)에 FIFO/EDD/CR을 손으로 적용해 순서 비교
- [ ] 13일: SMT2020 논문 초록·데이터셋 구성 읽기 (로드맵 3단계 준비)
- [ ] 14일: 10장 면접 질문에 1분 답변 연습, 막힌 부분을 해당 장으로 돌아가 복습

---

## 10. 면접 예상 질문

생산기술 면접관이 이 프로젝트를 보고 물어볼 만한 질문이다. 답의 방향만 적었다. 실제 답은 시뮬레이션 결과가 나온 뒤 자기 숫자로 채운다.

<details>
<summary>1. 왜 실제 FAB 전체가 아니라 15단계짜리 구간만 모델링했나요?</summary>

목적이 "설계 → 데이터 → 분석 → 결정" 흐름을 끝까지 보여주는 것이라서, 재진입 흐름·병목·배치·Q-time처럼 FAB 운영의 핵심 특성이 나타나는 최소 구간을 골랐다. 빠진 공정(이온주입, CMP, 금속배선 등)과 그 한계를 함께 밝힌다.
</details>

<details>
<summary>2. 사용한 숫자(처리 시간, MTBF 등)는 어디서 왔고, 그 숫자가 틀리면 결론은 어떻게 되나요?</summary>

가정값마다 근거(공개 데이터셋 SMT2020/MIMAC 참고 여부, 직접 가정 여부)를 표로 남겼다. 주요 가정을 바꾸는 민감도 분석으로 결론(병목 그룹, 증설 대수)이 유지되는지 확인했다. 데이터는 합성 데이터임을 밝힌다.
</details>

<details>
<summary>3. 시뮬레이션 결과가 맞는지 어떻게 검증했나요?</summary>

손계산 가동률과 시뮬레이션 가동률 비교, Little's Law(WIP ≈ TH × CT) 성립 확인, 투입량을 늘렸을 때 Operating Curve 모양이 나오는지 확인. warm-up 제외, 여러 번 반복 후 신뢰구간 보고.
</details>

<details>
<summary>4. 병목 설비의 가동률을 100% 가까이 올리면 좋은 것 아닌가요?</summary>

장비 활용 측면에선 좋아 보이지만, 변동성이 있는 한 대기 시간이 u/(1−u) 꼴로 급증해 사이클 타임과 재공이 폭발한다. 사이클 타임 목표를 지키는 가동률에서 운영하고, 그 이상이 필요하면 증설이나 변동성 감소로 대응한다.
</details>

<details>
<summary>5. 가용률은 높은데 처리량이 안 나오는 설비가 있다면 무엇을 보겠습니까?</summary>

E10 상태 중 Standby 비율을 본다. Standby가 높으면 설비가 아니라 투입(상류 병목, 디스패칭, 반송) 문제다. Productive 시간은 충분한데 처리량이 낮으면 가공 속도나 배치 충전율, 재작업(품질)을 본다 — OEE 분해와 같은 관점.
</details>

<details>
<summary>6. MTBF와 MTTR 중 무엇을 먼저 개선하겠습니까?</summary>

같은 가용률이라도 MTTR이 길면 한 번 설 때 큐가 크게 쌓여 사이클 타임에 더 나쁘다. 그래서 병목 설비라면 MTTR 단축(예비 부품, 수리 절차)을 먼저 검토하는 경우가 많다. 프로젝트에서는 시나리오 3 시뮬레이션으로 효과를 비교한다.
</details>

<details>
<summary>7. Q-time 위반을 줄이려면 어떻게 하겠습니까? 대가는요?</summary>

다음 공정 상황에 맞춘 투입 통제, Q-time 여유가 적은 로트 우선 디스패칭, 다음 공정 능력 확보. 통제가 강할수록 앞 공정이 놀아 처리량이 떨어지므로 위반 건수와 처리량을 함께 보고한다.
</details>

<details>
<summary>8. FIFO 말고 다른 디스패칭 규칙을 썼을 때 무엇이 좋아졌나요?</summary>

시나리오 4 결과로 답한다. 처리량보다는 납기 지연, Q-time 위반, 사이클 타임 분포에서 차이가 날 가능성이 높다는 점, 그리고 비교를 공정하게 하기 위해 공통 난수와 반복 실행을 썼다는 점을 함께 말한다.
</details>

<details>
<summary>9. 세정 배치 설비는 몇 로트가 찼을 때 돌려야 하나요?</summary>

부하에 따라 다르다. 부하가 높으면 꽉 채워 능력을 확보하고, 낮으면 작은 배치로 바로 돌리는 편이 대기가 짧다. 최소 배치 크기별 처리량·대기 시간 결과(시나리오 5)로 답한다.
</details>

<details>
<summary>10. 이 분석을 실제 FAB에 적용하려면 무엇이 더 필요합니까?</summary>

실제 MES/설비 상태 데이터, 반송(OHT) 모델, 레시피·설비 전용(dedication) 제약, 셋업과 재작업, 엔지니어링 로트, 더 긴 공정 경로. FactoryOps는 상태 기록 구조를 E10에 맞춰 두었으므로 실제 데이터로 바꿔 끼우는 구조를 설명할 수 있다.
</details>

---

## 11. 참고 자료 모음

**교과서**

- W. J. Hopp, M. L. Spearman, *Factory Physics*, 3rd ed., McGraw-Hill, 2008; Waveland Press 재발행, 2011.
- L. Mönch, J. W. Fowler, S. J. Mason, *Production Planning and Control for Semiconductor Wafer Fabrication Facilities*, Springer, 2013.
- M. Quirk, J. Serda, *Semiconductor Manufacturing Technology*, Prentice Hall, 2001.
- S. Nakajima, *Introduction to TPM: Total Productive Maintenance*, Productivity Press, 1988.

**표준**

- SEMI E10 — 설비 RAM과 가동률 정의. [SEMI Store](https://store-us.semi.org/products/e01000-semi-e10-specification-for-definition-and-measurement-of-equipment-reliability-availability-and-maintainability-ram-and-utilization)
- SEMI E79 — 설비 생산성(OEE) 정의. [SEMI 설비 성능 지표 소개](https://semi.org/en/products-services/standards/step/equipment-performance-metrics)

**논문**

- J. D. C. Little (1961), [doi:10.1287/opre.9.3.383](https://doi.org/10.1287/opre.9.3.383); Little (2011), [doi:10.1287/opre.1110.0940](https://doi.org/10.1287/opre.1110.0940)
- J. F. C. Kingman (1961), [doi:10.1017/S0305004100036094](https://doi.org/10.1017/S0305004100036094)
- S. S. Aurand, P. J. Miller (1997), "The operating curve," IEEE/SEMI ASMC, 391–397.
- G. K. Agrawal, S. S. Heragu (2006), [doi:10.1109/TSM.2005.863217](https://doi.org/10.1109/TSM.2005.863217)
- L. Mönch 외 (2011), [doi:10.1007/s10951-010-0222-9](https://doi.org/10.1007/s10951-010-0222-9)
- M. Mathirajan, A. I. Sivakumar (2006), [doi:10.1007/s00170-005-2585-1](https://doi.org/10.1007/s00170-005-2585-1)
- D. Kopp 외 (2020), SMT2020, [doi:10.1109/TSM.2020.3001933](https://doi.org/10.1109/TSM.2020.3001933)
- D. Kopp 외 (2020), Critical queue time constraints in SMT2020, WSC, [PDF](https://informs-sim.org/wsc20papers/194.pdf)

**한국어 입문**

- 삼성반도체 뉴스룸 「반도체 8대 공정」 연재 ([1탄](https://news.samsungsemiconductor.com/kr/%EB%B0%98%EB%8F%84%EC%B2%B4-8%EB%8C%80-%EA%B3%B5%EC%A0%95-1%ED%83%84-%EB%B0%98%EB%8F%84%EC%B2%B4-%EC%A7%91%EC%A0%81%ED%9A%8C%EB%A1%9C%EC%9D%98-%ED%95%B5%EC%8B%AC%EC%9E%AC%EB%A3%8C-%EC%9B%A8%EC%9D%B4))
