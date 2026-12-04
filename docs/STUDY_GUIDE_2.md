# FactoryOps AI 학습 가이드 2부: 갱신된 계획을 위한 공부

최종 수정: 2026-12-04 · 계획: [PLAN.md](PLAN.md) 4.2 · 실무 점검: [PRACTICE_REVIEW.md](PRACTICE_REVIEW.md) · 1부(기초): [STUDY_GUIDE.md](STUDY_GUIDE.md) · 공정: [PROCESS_CARDS.md](PROCESS_CARDS.md)

1부는 FAB 구조, 사이클 타임, Capa, E10 기본 상태, Q-time, 배치, 디스패칭을 다뤘다. 2부는 [PRACTICE_REVIEW.md](PRACTICE_REVIEW.md)에서 "흉내" 또는 "부분 반영"으로 판정된 곳을 **실무 방식으로 고치기 위해 알아야 할 것**을 모았다. 계획 순서대로 공부하면 각 작업을 시작할 때 필요한 지식이 준비된다.

![계획 순서와 공부 주제](img/study/00_map.svg)

## 읽는 법

이 문서는 **설명은 쉽게, 내용은 현업 수준으로** 쓴다. 각 장은 같은 순서다.

| 칸 | 하는 일 |
|---|---|
| **한 줄 요약** | 이 장에서 남길 문장 하나 |
| **쉽게 말하면** | 일상의 비유. 처음 읽을 때 감을 잡는 용도. 비유는 비유일 뿐이라 정확한 정의는 아래 칸이 기준이다 |
| **먼저 알아야 할 개념** | 이 장을 읽는 데 필요한 용어와 원리. 이미 알면 건너뛴다 |
| **현업 내용** | 실제 FAB에서 쓰는 정의, 기준, 판단. 면접에서 이 수준으로 말할 수 있어야 한다 |
| **그림, 공식과 예** | 개념도와 이 프로젝트 숫자로 계산한 예 |
| **면접에서는 이렇게** | 현업 용어로 한두 문장 |
| **셀프 체크, 출처** | 확인 질문과 근거 자료 |

> **그림과 숫자에 대해.** 그림은 이 문서를 위해 그린 개념도다. 그림 아래에 출처가 있는 값과 설명용 가정값을 구분해 적었다. SEMI 표준 원문은 유료라 직접 읽지 못했고, 표준을 인용한 업계 자료로 확인했다.

## 목차

0. [공통 기초 개념](#0-공통-기초-개념) — 모든 장에 나오는 말
1. [WPH와 Capa 계산](#1-wph와-capa-계산) — ⓪ 처리 시간 현실화
2. [E10 하위 상태와 MTTR 분해](#2-e10-하위-상태와-mttr-분해) — ② R3-7
3. [OEE를 E79 정의로](#3-oee를-e79-정의로) — ② R3-7
4. [카운터 기준 PM과 상태 기준 PM](#4-카운터-기준-pm과-상태-기준-pm) — ② R3-3 2부
5. [SPC 이탈 뒤의 흐름: OCAP, 설비 정지, 로트 보류](#5-spc-이탈-뒤의-흐름-ocap-설비-정지-로트-보류) — ③ R3-4b
6. [FDC: trace, 단계 창, 다변량](#6-fdc-trace-단계-창-다변량) — ③ R3-4b, R3-3
7. [설비 이벤트와 데이터 수집 (SECS/GEM, EDA)](#7-설비-이벤트와-데이터-수집-secsgem-eda) — ③ R3-6
8. [bay/chase와 ballroom, 통합 OHT](#8-baychase와-ballroom-통합-oht) — ④ R4-3
9. [설비 셋업: 반입부터 양산 이관까지](#9-설비-셋업-반입부터-양산-이관까지) — ④ R4-4
10. [생산관리 일일 지표: move, turn, 재공](#10-생산관리-일일-지표-move-turn-재공) — ⑤ R4-5
11. [공부 순서 체크리스트](#11-공부-순서-체크리스트)

---

## 0. 공통 기초 개념

뒤의 모든 장에서 설명 없이 쓰는 말이다. 처음이면 이 장부터 읽는다.

### 0.1 공장과 물건

| 용어 | 쉬운 뜻 | 현업 정의 |
|---|---|---|
| 웨이퍼 | 반도체를 만드는 동그란 판 | 지름 300mm 실리콘 원판. 한 장에 칩 수백 개 |
| 로트, FOUP | 웨이퍼 25장 묶음과 그 상자 | 로트 = 함께 이동·처리하는 단위(보통 25장). FOUP = 로트를 담는 밀폐 용기 |
| 공정 단계 (step) | 웨이퍼가 거치는 일 하나 | 경로(route) 위의 한 단계. 이 프로젝트는 15단계, 실제 제품은 수백~1,000단계 이상 |
| 설비, 챔버 | 일을 하는 기계와 그 안의 방 | 클러스터 설비 하나에 공정 챔버 2~4개. 실제 데이터와 정비는 챔버 단위로 움직이는 일이 많다 |
| 레시피 | 요리법 | 설비가 따르는 공정 조건 묶음(온도, 압력, 가스, 시간). 같은 설비도 레시피마다 센서값이 다르다 |
| MES | 공장의 관제탑 | 제조 실행 시스템. 로트가 어디서 무엇을 했는지 기록하고, 다음 단계와 보류·해제를 관리한다 |

### 0.2 시간과 흐름

| 용어 | 쉬운 뜻 | 현업 정의 |
|---|---|---|
| 처리량 (throughput) | 하루에 끝내는 양 | 단위 시간당 완료 로트·웨이퍼 수 |
| 가용률 (availability) | 기계가 "쓸 수 있는" 시간 비율 | 고장·PM을 뺀 시간 ÷ 전체 시간. 1부 5장 |
| 가동률 (utilization) | 쓸 수 있는 시간 중 "실제로 일한" 비율 | 가공 시간 ÷ 가동 가능 시간 |
| 병목 | 가장 바빠서 줄이 생기는 곳 | 가동률이 가장 높은 설비 그룹. 공장 전체 처리량의 상한을 정한다 |
| 재공 (WIP) | 공장 안에서 만들어지는 중인 물건 | Work In Process. 투입됐지만 아직 완료되지 않은 로트·웨이퍼 |
| 사이클 타임 | 들어와서 나갈 때까지 걸린 시간 | 투입부터 완료까지. 가공 시간 + 대기 시간 |

**가동률과 대기의 관계**는 이 문서 전체의 바탕이다. 설비가 바쁠수록 대기는 일정하게 늘지 않고 **갑자기** 늘어난다. 마트 계산대가 80%만 바빠도 가끔 줄이 생기고, 95%가 되면 줄이 끝없이 길어지는 것과 같다.

![가동률과 대기](img/study/12_queue.svg)

현업에서는 이를 **Kingman 근사식**으로 설명한다.

```
대기 시간 ≈ (도착 변동² + 처리 변동²) / 2 × 가동률 / (1 − 가동률) × 처리 시간
             └──── 변동 항 ────┘          └─── 가동률 항 ───┘
```

변동(고장, 들쭉날쭉한 도착)이 크면 곡선이 위로 올라가고, 가동률이 1에 가까우면 끝없이 커진다. 그래서 FAB은 병목도 100%까지 쓰지 않고 **부하 상한**(이 프로젝트 90%)을 둔다. 이 곡선을 사이클 타임으로 그린 것이 1부 4장의 Operating Curve다.

### 0.3 통계

| 용어 | 쉬운 뜻 | 현업 정의 |
|---|---|---|
| 평균 | 가운데 값 | 값의 합 ÷ 개수 |
| 표준편차 (σ, 시그마) | 값이 평균에서 평소 얼마나 벗어나나 | 흩어짐의 크기. SPC 관리 한계는 평균 ± 3σ |
| 정규분포 | 종 모양으로 흩어진 값 | 평균 근처가 가장 많고 멀어질수록 드물다. 측정값 대부분이 대략 이 모양 |
| 변동계수 (CV) | 평균에 비해 흩어짐이 얼마나 큰가 | σ ÷ 평균. Kingman 식의 "변동" |
| 지수분포 | 언제 올지 모르는 일의 간격 | 고장 간격 모델에 흔히 쓴다. CV = 1로 변동이 크다 |

![평균과 표준편차](img/study/11_sigma.svg)

±3σ 안에 값의 약 99.73%가 들어온다. 공정이 평소와 같다면 한계 밖 점은 **약 370번에 1번**만 우연히 나온다. 그래서 한계 밖 점이 나오면 "공정에 무언가 바뀌었다"고 판단한다(5장).

**출처**
- Hopp, W. J., Spearman, M. L., *Factory Physics*, 3rd ed., Waveland Press, 2011 (Kingman 근사식, 가동률과 대기, Little's Law)
- NIST/SEMATECH, [e-Handbook of Statistical Methods: 관리도](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc3.htm)
- D. C. Montgomery, *Introduction to Statistical Quality Control*, Wiley (±3σ와 평균 런 길이 370)
- 이 프로젝트: [STUDY_GUIDE.md](STUDY_GUIDE.md) 3~5장

---

## 1. WPH와 Capa 계산

**한 줄 요약**: 설비 능력은 "시간당 웨이퍼 수(WPH)"로 말하고, 필요 대수는 하루 부하를 설비 한 대의 실제 처리 능력으로 나눠 구한다.

**쉽게 말하면**: 복사기가 "분당 60장"이라고 적혀 있어도, 예열하고 원본을 올리는 시간이 매번 붙는다. 10장 복사는 생각보다 오래 걸린다. 반도체 설비도 같다. 광고하는 속도(WPH)에 로트마다 준비 시간이 더해진다. 하루에 복사할 양이 정해져 있으면, 복사기가 몇 대 필요한지 이 두 숫자로 계산할 수 있다.

**먼저 알아야 할 개념**
- **WPH (Wafers Per Hour)**: 설비가 시간당 처리하는 웨이퍼 수. 설비 회사가 공개하는 값은 최고 조건(같은 레시피 연속, 반송 대기 없음)의 값이다.
- **로트 고정 시간**: 웨이퍼 수와 관계없이 로트마다 드는 시간. 포토에서는 레티클(회로 원판) 교체, 정렬, 첫 장 확인.
- **부하**: 설비 그룹이 하루에 해야 하는 일의 양. 재진입 공정이면 방문 횟수를 곱한다(이 FAB은 층마다 한 번, 3번).
- **부하 상한**: 0.2절의 대기 곡선 때문에 가동률을 일부러 낮게 잡는 상한.

**현업 내용**
- 로트 시간 = **고정 시간 + 25장 ÷ WPH**. 고정 시간이 크면 로트가 작을수록 손해가 커진다.
- 정적 Capa 모델의 입력은 **계획 가동률, 순수 설비 시간(raw tool time), 부하 상한(plan load limit), 레시피 전용(recipe dedication)**이다. 순수 설비 시간에는 정지, 샘플링, 시험, 재작업을 넣지 않는다. 그것들은 비효율로 따로 본다.
- **레시피 전용**: 모든 설비가 모든 레시피를 돌릴 수 있는 것은 아니다. 예를 들어 오버레이를 맞추려고 중요한 층은 같은 노광기로 돌아오게 한다. 대수가 충분해도 전용 때문에 막힐 수 있다.
- 정적 모델은 가동률만 알려 주고 **사이클 타임은 알려 주지 않는다**. 그래서 시뮬레이션이나 대기 행렬 모델로 확인한다. 이 프로젝트의 시나리오 1이 이 구성이다.

![로트 처리 시간 비교](img/study/01_wph.svg)

**공식과 예**

```
필요 대수 = 하루 부하(장) ÷ (24h × 가용률 × 부하 상한 × 실제 WPH)

예: 하루 노광 1,650장 (22로트 × 3층 × 25장), 가용률 0.85, 부하 상한 0.90, 실제 WPH 100(가정)
    1대가 하루 처리 = 24 × 0.85 × 0.90 × 100 = 1,836장 → 1대면 충분
지금 모델: 로트당 65분 ≈ 23 WPH → 1대 하루 약 420장 → 4대 필요 (가동률 86%)
```

**면접에서는 이렇게**: "공개 WPH에 로트 고정 시간을 더해 실제 처리 시간을 잡고, 가용률과 부하 상한을 반영해 필요 대수를 산정했습니다. 정적 모델로는 사이클 타임을 볼 수 없어서 시뮬레이션으로 병목 가동률과 사이클 타임을 같이 확인했습니다."

**셀프 체크**

<details>
<summary>Q1. 설비 회사가 공개한 WPH를 그대로 Capa 계산에 쓰면 왜 안 되나?</summary>

공개 WPH는 최고 조건의 값이다. 실제로는 로트마다 고정 시간(레티클 교체, 정렬)이 붙고, 트랙이나 반송이 노광기를 기다리게 한다. 실제 WPH를 쓰거나, 고정 시간 + 25 ÷ WPH로 나눠 계산해야 한다.
</details>

<details>
<summary>Q2. 가동률 85%와 95%는 정적 모델에서 둘 다 "능력 안"이다. 무엇이 다른가?</summary>

대기다. 가동률 항 u/(1−u)는 85%에서 약 5.7, 95%에서 19로 세 배가 넘는다(0.2절 그림). 정적 모델은 이 차이를 보여 주지 못해서 부하 상한을 두거나 시뮬레이션으로 확인한다.
</details>

**출처**
- ASML, [TWINSCAN NXT:2000i](https://www.asml.com/products/duv-lithography-systems/twinscan-nxt2000i) (최고 생산성 하루 4,600장), [NXT:2050i](https://www.asml.com/products/duv-lithography-systems/twinscan-nxt2050i) (시간당 295장)
- Winter Simulation Conference 2019, [정적 Capa 계획 입력값](https://www.informs-sim.org/wsc19papers/221.pdf) (계획 가동률, 순수 설비 시간, 부하 상한, 레시피 전용)
- Winter Simulation Conference 1998, [정적 모델의 한계와 여유 Capa 10~30%](https://www.informs-sim.org/wsc98papers/136.PDF)
- Winter Simulation Conference 2018, [Operating Curve와 유효 처리 시간](https://www.informs-sim.org/wsc18papers/includes/files/310.pdf)
- 이 프로젝트: [FAB_MODEL.md](FAB_MODEL.md) 4.1 (SMT2020에서 가져온 로트당 시간)

---

## 2. E10 하위 상태와 MTTR 분해

**한 줄 요약**: 고장 시간을 "기다린 시간"과 "고친 시간"으로 나눠야 무엇을 개선할지 정할 수 있다.

**쉽게 말하면**: 자동차가 고장 나서 5일 만에 돌아왔다. 정비소가 붐벼서 2일 기다리고, 부품이 없어 2일 기다리고, 실제로 고친 건 반나절, 시운전에 반나절이었다. 이걸 모르고 "정비사 실력을 키우자"고 하면 헛수고다. 부품을 미리 두는 게 답이다. 설비도 같다.

**먼저 알아야 할 개념**
- **SEMI E10**: 반도체 설비의 시간을 상태별로 나누는 업계 표준. 1부 5장에서 6개 기본 상태를 배웠다.
- **MTBF (Mean Time Between Failures)**: 고장과 고장 사이 평균 시간. 길수록 좋다.
- **MTTR (Mean Time To Repair)**: 고장 한 번을 복구하는 평균 시간. 짧을수록 좋다.
- **가용률과의 관계**: 고장만 보면 가용률 ≈ MTBF ÷ (MTBF + MTTR). MTTR을 줄이는 것과 MTBF를 늘리는 것은 같은 가용률을 올리는 두 방법이다.
- **변동**: 평균이 같아도 가끔 아주 긴 고장이 있으면 대기가 크게 늘어난다(0.2절 Kingman 식의 변동 항).

**현업 내용**
- E10은 기본 상태 아래에 **하위 상태**를 둔다. 비계획 정지에는 **정비 대기, 수리, 소모품·약액 교체, 규격 밖 투입물, 시설 문제**가 있고, 사용자가 하위 상태를 더 정의할 수 있다(2021년 개정에서 명확해짐).
- 현업 지표 관리 도구는 "부품 대기 중인 설비 수" 같은 지표를 하위 상태나 사유 코드로 센다.
- MTTR뿐 아니라 **수리 시간의 변동**과 **green-to-green 시간**(정지 시작부터 다시 생산 가능할 때까지 전체)을 사이클 타임에 중요한 지표로 본다.
- MTBF는 **생산 시간 기준(MTBFp)**으로도 본다. 달력 기준 MTBF는 한가한 설비가 좋아 보이게 만든다. 고장은 주로 일을 할 때 나기 때문이다.

![E10 상태와 MTTR 분해](img/study/02_e10_mttr.svg)

**공식과 예**

```
MTTR = 비계획 정지 시간 합 ÷ 고장 횟수
     = 정비 대기 + 부품 대기 + 수리 + 검증 (각각의 평균)
MTBF(달력)  = 가동 가능 시간 ÷ 고장 횟수     ← 지금 API
MTBFp       = 생산 시간 ÷ 고장 횟수            ← E10 생산 시간 기준

예: Photo MTTR 11.8h. 대기가 7h, 수리 3h, 검증 1.8h라면(가정)
    → 예비 부품과 당직 체계가 수리 기술 교육보다 효과가 크다
```

**면접에서는 이렇게**: "E10 비계획 정지를 정비 대기, 부품 대기, 수리, 검증으로 나눠 MTTR을 분해했고, 대기 비중이 큰 설비부터 예비 부품 상주를 제안했습니다."

**셀프 체크**

<details>
<summary>Q1. MTTR이 같은 두 설비 중 어느 쪽에 예비 부품을 먼저 두어야 하나?</summary>

MTTR 중 부품 대기 비중이 큰 쪽이다. 수리 시간이 긴 설비는 부품이 아니라 정비 절차나 기술이 문제다. 하위 상태가 없으면 이 구분을 못 한다.
</details>

<details>
<summary>Q2. 엔지니어링 시간은 가동 시간인가 정지 시간인가?</summary>

E10과 E79에서는 가동 시간(Uptime)이다. 설비는 멀쩡하고 실험에 쓰고 있을 뿐이다. 지금 `r3_oee.py`는 정지 쪽에 넣었다(모델에서 0시간이라 숫자는 같음). R3-7에서 고친다.
</details>

**출처**
- SEMI, [E10 사양 소개](https://store-us.semi.org/products/e01000-semi-e10-specification-for-definition-and-measurement-of-equipment-reliability-availability-and-maintainability-ram-and-utilization), [E-RAMP 개정 소식(2021, 하위 상태 정의 명확화)](https://www.semi.org/en/standards-watch-2021March/e-ramp-standard-updated)
- 하위 상태 목록이 실린 특허: [E10 reporting tool (US5740429)](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/5740429), [웨이퍼 FAB 데이터 수집 (US6952656)](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6952656)
- INFICON FabTime, [Tracking the Right Equipment Reliability Metrics](https://www.inficon.com/ko/소식/tracking-the-right-equipment-reliability-metrics) (수리 시간 변동, green-to-green), [뉴스레터 10.03](https://inficon.com/media/11305/download/FabTimeNewsletter10.03.pdf) (부품 대기를 하위 상태로 세기)

---

## 3. OEE를 E79 정의로

**한 줄 요약**: OEE는 설비 시간 100% 중 "좋은 제품을 이론 속도로 만든 시간"의 비율이고, 손실을 가용·운전·속도·품질 네 곳으로 나눠 찾는다.

**쉽게 말하면**: 피자 가게 오븐을 생각하자. 하루 24시간 중 청소·고장으로 못 쓴 시간(가용 손실), 주문이 없어 꺼져 있던 시간(운전 손실), 문을 자주 열어 천천히 구운 시간(속도 손실), 태워서 버린 피자(품질 손실)를 빼면, 남는 것이 "제대로 일한 시간"이다.

**먼저 알아야 할 개념**
- **이론 처리 시간**: 레시피대로 막힘 없이 처리하면 걸리는 시간. 배치 설비는 배치가 꽉 찼을 때 로트 하나 몫.
- **짧은 정지**: 몇 분짜리 멈춤(정렬 재시도, 센서 경보). E10 상태는 생산으로 남지만 속도를 떨어뜨린다.
- **재작업, 폐기**: 불량을 다시 처리하거나 버리는 것. 그 로트에 쓴 설비 시간은 품질 손실이다.

**현업 내용**
- SEMI E79는 OEE를 **가용 효율, 운전 효율, 속도 효율, 품질 효율**로 나눈다. 운전 효율 × 속도 효율을 성능 효율이라 부른다.
- **가용 효율 = E10 가동 시간 ÷ 전체 시간**. 가동 시간 = 생산 + 대기 + 엔지니어링.
- 속도 효율은 "생산 시간 중 이론 속도로 일했다면 필요했을 시간의 비율"이다. 배치 덜 참, 짧은 정지, 느린 처리가 여기서 드러난다.
- 병목이 아닌 설비는 운전 손실(일 없음)이 큰 것이 정상이다. **OEE는 병목 설비에서 가장 의미가 크다.**
- R3-2는 이 구조를 이미 따른다. 엔지니어링 처리만 다르다.

![OEE 분해](img/study/03_oee.svg)

**면접에서는 이렇게**: "SEMI E79 정의로 OEE를 가용·운전·속도·품질 효율로 분해했고, 병목인 Photo에서 손실이 큰 순서로 개선 과제를 정했습니다."

**셀프 체크**

<details>
<summary>Q. 설비가 일이 없어서 놀고 있는 시간(대기)은 OEE의 어느 손실인가?</summary>

운전 효율 손실이다. 설비는 가동 가능(가용 효율에는 포함)하지만 생산하지 않았다.
</details>

**출처**
- SEMI, [E79 사양 소개](https://store-dev2.semi.org/products/e07900-semi-e79-specification-for-definition-and-measurement-of-equipment-productivity)
- INFICON, [What Do We Mean When We Refer to Tool Availability?](https://www.inficon.com/en/news/what-do-we-mean-when-we-refer-to-tool-availability) (E79 가용 효율 = E10 가동 시간)
- 이 프로젝트: [R3_OEE_LOSS.md](scenarios/R3_OEE_LOSS.md)

---

## 4. 카운터 기준 PM과 상태 기준 PM

**한 줄 요약**: 실무 PM은 날짜가 아니라 "얼마나 썼나"(웨이퍼 수, RF 시간)로 걸고, 상태 기준 PM은 그보다 나은지 비교해야 의미가 있다.

**쉽게 말하면**: 자동차 엔진오일을 6개월마다 갈 수도(날짜 기준), 5,000km마다 갈 수도(카운터 기준), 오일 경고등이 켜지면 갈 수도(상태 기준) 있다. 차를 거의 안 타는 사람이 6개월마다 갈면 낭비고, 매일 장거리를 뛰는 사람은 너무 늦다. 그래서 정비소는 보통 주행거리로 안내한다. "경고등 기준이 낫다"고 주장하려면 날짜가 아니라 **주행거리 기준과** 비교해야 한다.

**먼저 알아야 할 개념**
- **플라스마, RF**: 가스에 고주파(RF) 전력을 걸어 만든 이온화된 기체. 식각·증착 챔버 안에서 웨이퍼를 깎거나 막을 쌓는다. [PROCESS_CARDS.md](PROCESS_CARDS.md) 2·4장.
- **챔버 오염과 drift**: 공정 부산물(폴리머)이 챔버 벽에 쌓이면 플라스마 상태가 조금씩 바뀌어 결과가 서서히 흘러간다(drift).
- **시즈닝**: PM 직후 빈 웨이퍼로 몇 번 공정을 돌려 챔버 벽을 정상 상태로 만드는 일.
- **허용 창**: PM 기준에 딱 맞출 필요 없이 "이 범위 안에서 하면 된다"는 여유. 생산이 한가한 때를 고를 수 있다.

**현업 내용**
- 챔버 세정 PM은 **처리 웨이퍼 수 또는 RF 누적 시간** 중 먼저 기준을 넘는 쪽으로 건다. 특허 예시로 RF 약 100시간마다다.
- PM 주기(MTBPM)는 설비 회사 권고값에서 시작한다. 생산 영향이 적은 때에 할 수 있도록 **허용 창**을 둔다.
- PM 뒤에는 시즈닝과 시험 웨이퍼 검증을 한다. 부품을 꺼내 닦는 습식 세정은 24시간을 넘기도 한다.
- 상태 기준 PM은 센서(반사 전력, DC bias, 식각 속도)가 나빠지는 신호로 PM을 건다. R3-3 1부의 실측 데이터에서 로트 안 drift와 DC bias 추세가 그 신호였다.
- 비교할 때는 **늦은 PM의 대가(불량, 고장)**와 **이른 PM의 대가(정지 시간, 부품비)**를 함께 본다.

![PM 기준 비교](img/study/04_pm.svg)

**공식과 예**

```
카운터 PM 시점 = RF 누적 ≥ 기준 × (0.9 ~ 1.1) 인 구간에서 생산 영향이 적은 때
비교 항목      = 가동률, 재공, PM 횟수, PM 직전 불량(덜 깎임 등)
```

**면접에서는 이렇게**: "식각 PM을 RF 시간 카운터와 허용 창으로 모델링해 실무 기준선을 만들고, SPC 알람 기반 상태 기준 PM과 가동률, 재공, 불량으로 비교했습니다."

**셀프 체크**

<details>
<summary>Q. 상태 기준 PM이 카운터 기준보다 PM 횟수를 늘릴 수도 있나?</summary>

있다. drift가 빠른 챔버는 카운터 기준보다 일찍 알람이 울린다. 상태 기준의 장점은 횟수를 줄이는 것만이 아니라 **필요할 때 하는 것**이다.
</details>

**출처**
- 카운터 기준 세정 스케줄: [특허 US6168672](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6168672) (웨이퍼 수와 RF 시간 중 먼저 넘는 쪽), [특허 US7135412](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7135412) (RF 약 100시간 예)
- PM 허용 창과 설비 회사 권고 MTBPM: [특허 US7444200](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7444200)
- 습식 세정 PM 시간: [특허 US6499492](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6499492)
- 이 프로젝트: [R3_FDC_SPC.md](scenarios/R3_FDC_SPC.md) 5장(drift 근거), [PROCESS_CARDS.md](PROCESS_CARDS.md) 4장(식각 소모품과 PM)

---

## 5. SPC 이탈 뒤의 흐름: OCAP, 설비 정지, 로트 보류

**한 줄 요약**: 관리 한계를 넘으면 "불량"이 아니라 "평소와 다르다"는 뜻이고, 실무는 그때 설비와 로트를 멈추고 정해진 절차로 확인한 뒤 푼다.

**쉽게 말하면**: 평소 체온이 36.3~36.9℃인 아이가 37.5℃가 됐다. 아직 위험한 고열(규격 한계)은 아니지만 평소와 다르다(관리 한계 이탈). 그래서 학교를 쉬고(설비 정지), 다른 아이와 떨어지고(로트 보류), 병원 체크리스트대로 확인하고(OCAP), 열이 내린 걸 확인한 뒤 등교한다(검증 후 해제). 고열이 된 뒤에 움직이면 늦다.

**먼저 알아야 할 개념**
- **SPC (Statistical Process Control)**: 공정 데이터를 관리도에 찍어 평소와 다른지 통계로 판단하는 방법.
- **관리도**: 시간 순서로 측정값을 찍고 중심선과 관리 한계를 그은 그래프.
- **σ와 ±3σ**: 0.3절. 한계 밖 점이 우연히 나올 확률은 약 0.27%.
- **Western Electric(WE) 규칙**: 한계 밖 한 점 말고도 "평소와 다름"을 잡는 규칙. WE1 한 점이 ±3σ 밖, WE2 연속 3점 중 2점이 같은 쪽 ±2σ 밖, WE3 연속 5점 중 4점이 같은 쪽 ±1σ 밖, WE4 연속 8점이 중심선 한쪽. 이 프로젝트 R3-4 API가 같은 정의를 쓴다.
- **오경보와 놓침**: 규칙을 많이 켤수록 작은 변화도 잡지만 헛알람도 늘어난다. R3-3 1부 3장에서 실측 데이터로 이 균형을 봤다.

**현업 내용**
- **관리 한계 ≠ 규격 한계.** 관리 한계(±3σ)는 공정이 평소 움직이는 범위로 데이터에서 정한다. 규격 한계는 제품이 받아들일 수 있는 범위로 설계가 정한다. 관리 한계로 잡으면 불량이 나기 전에 대응할 수 있다.
- **OCAP (Out-of-Control Action Plan)**: 이탈마다 미리 정한 점검 체크리스트. 공정 단계별로 ID가 있다. 종이에서 시스템으로 옮겨 왔다.
- **자동 처분**: SPC·FDC 시스템이 MES와 연결되어 **로트 보류, 웨이퍼 보류, 설비 정지(inhibit)**를 건다. 해제는 권한 있는 사람이 검증 결과를 남긴 뒤에 한다.
- 관리 한계는 **레시피(단계)별**로 따로 둔다. 레시피마다 압력과 전력이 다르기 때문이다. 실제 공장은 설비보다 **챔버·웨이퍼** 단위로 움직인다.
- 정지 시간은 E10 정지로 기록되고 OEE 가용 손실이 된다(2·3장과 연결).

![SPC와 OCAP 흐름](img/study/05_spc_ocap.svg)

**면접에서는 이렇게**: "관리 한계 이탈 시 OCAP에 따라 설비를 생산 금지로 바꾸고 해당 로트를 보류하는 흐름을 만들었습니다. 해제는 검증 결과를 남긴 뒤에만 가능하고, 정지 시간은 E10 기록에 남아 OEE 손실로 집계됩니다."

**셀프 체크**

<details>
<summary>Q1. 관리 한계를 넘었지만 규격 안이면 로트를 보류해야 하나?</summary>

보통 보류하고 확인한다. 관리 이탈은 공정이 바뀌었다는 신호라서, 같은 원인이 다음 로트에서는 규격 밖 불량이 될 수 있다. 보류된 로트는 계측 결과로 진행, 재작업, 폐기를 정한다.
</details>

<details>
<summary>Q2. 왜 레시피마다 관리 한계를 따로 두나?</summary>

같은 식각 설비라도 산화막 레시피와 실리콘 레시피는 압력·전력 목표가 다르다. 한 한계로 보면 레시피가 바뀔 때마다 헛알람이 울리거나, 한계를 넓혀서 진짜 이상을 놓친다.
</details>

**출처**
- NIST/SEMATECH, [e-Handbook of Statistical Methods: 관리도](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc3.htm)
- OCAP과 MES 연결: [특허 US6970758](https://patents.google.com/patent/US6970758), 설비 정지·로트 보류·해제: [특허 US6303395](https://patents.google.com/patent/US6303395)
- 종이 OCAP에서 시스템으로: [Applied Materials Nanochip 2019](https://www.appliedmaterials.com/us/en/nanochip-fab-solutions/nanochip-fab-solutions-july-2019/ai-will-enable-next-generation-quality-systems.html)
- 자동 처분(알람, 로트·웨이퍼 보류): [PDF Solutions Exensio Process Control](https://www.sap.com/products/scm/partners/pdf-solutions-inc-exensio-process-control.html) (업체 자료)
- 이 프로젝트: R3-4 API의 WE 규칙 정의(`src/FactoryOps.Api/Spc/WesternElectricRules.cs`), [R3_FDC_SPC.md](scenarios/R3_FDC_SPC.md) 3장

---

## 6. FDC: trace, 단계 창, 다변량

**한 줄 요약**: 센서 기록을 레시피 단계별로 잘라 요약해야 작은 이상이 보이고, 여러 센서를 함께 보면 하나씩 볼 때 놓치는 이상도 잡힌다.

**쉽게 말하면**: 달리기 선수의 심박수를 준비운동, 본 달리기, 정리운동 전부 합쳐 평균 내면 아무것도 알 수 없다. 본 달리기 구간만 떼어 봐야 "오늘 컨디션이 평소와 다르다"가 보인다. 또 심박수만 보면 정상이고 호흡만 봐도 정상인데, "심박수는 낮은데 호흡이 가쁘다"는 조합이 이상 신호일 수 있다.

**먼저 알아야 할 개념**
- **FDC (Fault Detection and Classification)**: 설비 센서값으로 이상을 찾고 원인을 분류하는 시스템. SPC가 결과(계측값)를 본다면, FDC는 과정(센서)을 본다.
- **trace**: 웨이퍼 한 장 처리 동안 센서가 초당 여러 번 남긴 기록. 예: 5Hz면 초당 5개.
- **요약 통계**: trace를 숫자 몇 개로 줄인 것. 평균, 표준편차, 최소, 최대, 기울기, 적분.
- **상관**: 두 값이 함께 움직이는 정도. 압력이 오르면 반사 전력도 오르는 식.

**현업 내용**
- trace를 **레시피 단계별 창**으로 나누고 창 안에서 요약값을 낸다. 웨이퍼 한 장이 항목별 숫자 몇 개가 되고, 관리도에 한 점이 된다.
- 창을 정하는 일은 대부분 사람이 하고, FDC에서 비용이 큰 일 중 하나로 꼽힌다. 그래서 창을 자동으로 정하는 기술도 있다.
- 항목 하나씩 보는 것(단변량) 외에 여러 항목을 함께 보는 **Hotelling T²**(평소 조합에서 얼마나 멀리 떨어졌나를 하나의 거리로)와 **PCA**(서로 얽힌 여러 센서를 몇 개의 축으로 줄이기)를 쓴다.
- 클러스터 설비는 **챔버마다** FDC를 따로 본다. 챔버마다 상태와 PM 시점이 다르기 때문이다.

![FDC 단계 창](img/study/06_fdc.svg)

**면접에서는 이렇게**: "trace를 레시피 단계 창으로 요약해 웨이퍼 단위 FDC 지표를 만들고, 단변량 관리도와 함께 T²로 다변량 이상도 감시했습니다." (T²는 아직 하지 않았다. R3-3 추가 작업에서 하면 이렇게 말할 수 있다.)

**셀프 체크**

<details>
<summary>Q. 공정 전체 평균을 쓰면 왜 안 되나?</summary>

안정화 단계와 주 식각 단계는 압력과 전력이 전혀 다르다. 전체 평균은 단계 길이가 조금만 바뀌어도 크게 흔들리고, 정작 중요한 주 식각 단계의 작은 변화를 묻어 버린다.
</details>

**출처**
- 단계 창과 수동 창 정의의 비용: [특허 US11687439 (자동 창 생성)](https://patents.google.com/patent/US11687439)
- 요약 통계 종류와 다변량(T², PCA): [BISTel eFDC 데이터시트](https://origin-www.synopsys.com/content/dam/synopsys/silicon/datasheets/bistel-efdc.pdf) (업체 자료)
- SPC가 설비·로트 단위인데 공장은 챔버·웨이퍼 단위라는 지적: [특허 US6970758](https://patents.google.com/patent/US6970758)
- 이 프로젝트: [R3_FDC_SPC.md](scenarios/R3_FDC_SPC.md) 2장(SF6 단계 창), [PROCESS_CARDS.md](PROCESS_CARDS.md) 4장(식각 센서 목록)

---

## 7. 설비 이벤트와 데이터 수집 (SECS/GEM, EDA)

**한 줄 요약**: 설비는 "지금 생산 중"이라는 상태를 보내지 않고 "처리를 시작했다" 같은 이벤트를 보내며, 상태는 호스트가 이벤트로 판단한다.

**쉽게 말하면**: 택배는 "지금 배송 중"이라는 상태를 계속 보내지 않는다. "집화", "터미널 도착", "배송 출발", "배송 완료" 같은 사건이 생길 때마다 알리고, 앱이 그걸 보고 "지금은 배송 중"이라고 보여 준다. 설비도 사건(이벤트)을 보내고, 공장 시스템이 상태를 판단한다.

**먼저 알아야 할 개념**
- **프로토콜**: 두 기계가 대화하는 약속(말의 순서와 형식).
- **호스트**: 공장 쪽 시스템(MES, 데이터 수집 서버). 설비와 대화하는 상대.
- **이벤트와 상태**: 이벤트는 순간에 일어난 일("시작했다"), 상태는 일정 기간 이어지는 모습("생산 중"). 상태는 이벤트와 이벤트 사이의 구간이다.
- **상태 기계 (state machine)**: "이 상태에서 이 이벤트가 오면 저 상태로 간다"는 규칙 표. 이벤트로 상태를 판단하는 규칙을 이렇게 적는다.

**현업 내용**
- **SECS/GEM**: 설비와 호스트가 주고받는 SEMI 표준. 설비는 **수집 이벤트**(고유 ID, CEID)로 "무엇을 하고 있는지" 알린다. 호스트가 이벤트에 **보고서**(데이터 변수, 상태 변수)를 연결해 두면 이벤트와 함께 값이 온다. 메시지 예: S2F33 보고서 정의, S6F11 이벤트 보고.
- **알람**: GEM은 알람마다 **발생과 해제 두 개의 이벤트**를 요구한다. 알람 시간 = 해제 시각 − 발생 시각.
- **EDA (Interface A, SEMI E134)**: 고속 센서 데이터용. 클라이언트가 **수집 계획(DCP)**을 정의하고 활성화하면 설비가 보고서를 계속 보낸다. 계획에는 trace, 이벤트, 예외를 넣을 수 있다.
- **E116**: 설비 상태를 자동으로 추적해 E10 상태로 연결하는 표준.
- 이벤트 기반으로 바꾸면 **데이터 품질 검사**가 따라와야 한다: 이벤트 누락(시작은 있는데 완료가 없음), 순서 뒤바뀜, 설비 시계 오차.

![설비 이벤트와 상태 판단](img/study/07_events.svg)

**면접에서는 이렇게**: "설비 시뮬레이터가 GEM 방식의 수집 이벤트와 알람 발생·해제를 보내고, 서버가 상태 기계로 E10 상태를 판단하게 만들었습니다. 이벤트 누락과 순서 오류는 데이터 품질 규칙으로 잡았습니다."

**셀프 체크**

<details>
<summary>Q. 이벤트로 상태를 판단하면 직접 쓰는 것보다 무엇이 좋은가?</summary>

사람 기록의 누락·지연이 없고, 모든 설비에 같은 규칙이 적용된다. 판단 규칙 자체를 검증할 수 있다(예: 처리 완료 뒤 다음 시작까지 = 대기). 대신 이벤트 누락과 시각 오류를 잡는 검사가 필요하다.
</details>

**출처**
- Cimetrix, [SECS/GEM 용어](https://www.cimetrix.com/secs-gem-terminology)
- Cimetrix 블로그(PDF Solutions 재게시), [GEM 수집 이벤트](https://ja.pdf.com/secs-gem-series-gem-collection-events), [GEM 알람](https://ja.pdf.com/secs-gem-series-alarms)
- Cimetrix, [SEMI E134 (EDA 수집 계획)](https://cimetrix.com/semi-e134)
- SEMI, [E10과 E116의 연결](https://www.semi.org/en/update-semi-e10-and-future-semi-equipment-performance-and-productivity-standards)

---

## 8. bay/chase와 ballroom, 통합 OHT

**한 줄 요약**: 클린룸은 벽으로 나눈 bay/chase와 벽 없는 ballroom 중에서 고르고, 반송을 하나의 OHT로 묶으면 옮기는 횟수가 준다.

**쉽게 말하면**: 학교 건물을 생각하자. bay/chase는 교실마다 앞쪽은 학생 공간, 뒤쪽은 벽 너머 창고가 있는 구조다. 정리가 잘 되지만 공간이 나뉜다. ballroom은 벽 없는 큰 강당이다. 자리를 자유롭게 바꿀 수 있지만 강당 전체를 깨끗하게 유지해야 한다. 통합 OHT는 갈아타지 않고 한 번에 가는 버스다. 갈아탈 때마다 기다리는 시간이 사라진다.

**먼저 알아야 할 개념**
- **클린룸 청정도**: 공기 1m³에 든 먼지 수로 등급을 매긴다(ISO 14644-1). 예: ISO 5등급 ≈ 옛 미국 기준 Class 100. 숫자가 작을수록 깨끗하다.
- **FFU, 다운플로**: 천장의 필터 팬(FFU)이 깨끗한 공기를 아래로 내려보내 먼지를 바닥으로 밀어낸다. 면적이 넓을수록 FFU와 공조 비용이 크다.
- **로드 포트**: 설비 앞면의 FOUP 받는 곳. 웨이퍼가 공기에 노출될 수 있는 쪽이라 가장 깨끗해야 한다.
- **OHT, 스토커, AMHS**: OHT는 천장 레일을 달리는 반송 차량, 스토커는 FOUP 보관 창고, AMHS는 자동 반송 시스템 전체.
- **interbay / intrabay**: 베이 사이 반송 / 베이 안 반송.

**현업 내용**
- **bay/chase**: 설비 앞(로드 포트)은 깨끗한 베이, 뒤는 청정도가 낮은 chase. 벽으로 나뉜다. 정비가 쉽고 베이 청정 관리가 쉽다.
- **ballroom**: 베이와 chase 사이 벽을 없앤 큰 방. 배치가 유연하다. 대신 넓은 공간 전체의 공기를 깨끗하게 해야 한다.
- 가운데 spine에 interbay 반송을 두고 양옆에 베이를 붙이는 설계는 300mm 시제품 설계에도 쓰였다.
- **통합 OHT**: 베이 안과 베이 사이를 OHT 한 레일망으로 잇는다. 설비 간 이동이 반송 3번(베이 OHT → 스토커 → spine)에서 2번으로 준다. 계측 설비를 여러 베이가 나눠 쓰기 쉬워진다.
- ballroom이어도 OHT 직선 구간 때문에 설비 앞면은 일렬로 맞춘다.

![bay/chase와 ballroom](img/study/08_layout.svg)

**면접에서는 이렇게**: "bay/chase와 ballroom을 면적, 반송 횟수와 거리, 증설 유연성으로 비교했고, 포토의 진동·오염 분리 조건을 지키는 안을 골랐습니다."

**셀프 체크**

<details>
<summary>Q. 이 프로젝트에서 ballroom이 유리할 수 있는 이유는?</summary>

계측 설비 2대를 세 층의 식각 뒤에 모두 쓰고, 포토 → 식각 → 계측 이동이 잦다. 통합 OHT면 반송 횟수가 줄고, 계측을 포토와 식각 사이에 두는 배치가 가능하다. 다만 포토의 진동·오염 분리(R4-2의 배치 규칙)는 벽 없이 거리와 바닥 구조로 지켜야 한다.
</details>

**출처**
- ISO 14644-1:2015, *Cleanrooms and associated controlled environments — Part 1: Classification of air cleanliness by particle concentration* (청정도 등급)
- Semiconductor Digest, [IDC 300mm 시제품 설계 (spine)](https://sst.semiconductor-digest.com/?p=43610), [클린룸 반송 동향](https://sst.semiconductor-digest.com/?p=39635)
- Winter Simulation Conference 2000, [통합 AMHS 비교](https://informs-sim.org/wsc00papers/208.PDF)
- MIT.nano, [Cleanroom Organization: Bay vs. Chase](https://mitnano.mit.edu/node/529)
- 이 프로젝트: [R4_LAYOUT.md](scenarios/R4_LAYOUT.md), [STUDY_GUIDE.md](STUDY_GUIDE.md) 2장(FAB 구조)

---

## 9. 설비 셋업: 반입부터 양산 이관까지

**한 줄 요약**: 설비는 "자리와 유틸리티 준비 → 반입 → 연결 → 시동 → 검증 → 양산 이관" 순서로 들어오고, 일정은 설비 제작보다 자리 준비에서 늦어지기 쉽다.

**쉽게 말하면**: 새 집에 대형 냉장고와 세탁기를 들이는 것과 같다. 먼저 콘센트와 수도·배수관을 놓고 바닥을 튼튼히 한다(자리 준비). 냉장고를 문으로 들여와 자리에 놓고 수평을 맞춘다(반입). 전기와 물을 잇는다(연결). 켜서 제대로 도는지 본다(시동). 며칠 써 보며 온도가 맞는지 확인한다(검증). 그다음에야 음식을 넣는다(양산). 콘센트가 없으면 냉장고가 와도 못 쓴다.

**먼저 알아야 할 개념**
- **유틸리티**: 설비가 쓰는 전기, 냉각수(PCW), 초순수(UPW), 압축 공기(CDA), 질소, 공정 가스, 약액, 배기, 진공. [PROCESS_CARDS.md](PROCESS_CARDS.md) 7장 표.
- **POC (Point Of Connection)**: 공장 배관과 설비를 잇는 연결점.
- **VMB (Valve Manifold Box)**: 가스를 여러 설비로 나눠 보내는 분배함.
- **subfab**: 클린룸 아래층. 펌프, 칠러, RF 발생기, 배기 처리 장치를 둔다. [R4_LAYOUT.md](scenarios/R4_LAYOUT.md) 3.5절.
- **qualification (qual)**: 설비가 생산해도 되는지 시험 웨이퍼로 확인하고 승인하는 과정.

**현업 내용**
- 유틸리티(초순수, 가스 분배함 VMB, 배기)가 **연결 준비 완료** 상태가 된 뒤에 설비를 반입하고 연결한다.
- **반입(move-in)**: 반입구에서 클린룸 자리까지 옮기고, 위치를 잡고 수평을 맞춘다. 필요하면 받침대·진동 차단대를 먼저 놓는다.
- **연결(hook-up)**: 설비를 POC에 잇는다. 전기, 가스, 진공, 배기. subfab에 펌프·칠러 같은 보조 설비를 놓고 연결한다.
- **시동·조정(start-up)**: 설비를 설정하고 각 장치가 제대로 도는지 확인한다.
- **검증(qualification)**: 설치·검증 계획에 따라 체크리스트로 승인한다. 시험 웨이퍼로 성능(포토는 오버레이·CD, 식각은 식각 속도·균일도, 공통으로 파티클)을 확인한다.

![셋업 일정](img/study/09_setup.svg)

**면접에서는 이렇게**: "노광기 증설을 반입, hook-up, start-up, qual 단계로 나눠 일정을 세웠고, 바닥 보강과 유틸리티 연결 준비가 임계 경로라서 설비 도착 전에 끝나도록 계획했습니다."

**셀프 체크**

<details>
<summary>Q. 노광기 증설에서 일정을 가장 크게 늦출 수 있는 것은 무엇인가?</summary>

설비 제작 기간 외에는 자리 준비다. 바닥 보강, 진동 차단, 정밀 온도 냉각수, 배기 용량이 설비 도착 전에 끝나 있어야 한다. R4-2에서 Photo 증설 자리를 미리 잡아야 한다고 한 것이 이 때문이다.
</details>

**출처**
- iRecruit, [FAB 건설 일정: 착공에서 첫 웨이퍼까지](https://www.irecruit.co/insights/semiconductor-fab-construction-timeline-groundbreaking-first-wafer) (유틸리티 연결 준비 → 반입·연결·시운전)
- Exyte, [Tool Install](https://www.exyte.net/About-Us/Innovation-And--Experts/Tool-Install-Meeting-demands-of-complex-semiconductor-projects), SSOE, [Tool install 소개](https://www.ssoe.com/wp-content/uploads/ssoe_tool-install_brochure.pdf) (반입·배치·연결, 받침대)
- ACCRETECH, [설비 시동](https://www.accretech.com/en/product/semicon/support/starting_up.html)
- University of Maryland FabLab, [설비 도입 안전 체크리스트](https://www.nanocenter.umd.edu/fablab/documents/safety.checklists_for_bringing_fablab_tools_on_line.doc) (설치·검증 계획)
- ABM, [반도체 시설 준비 단계](https://www.abm.com/perspectives/guide-to-semiconductor-readiness)
- 위 자료는 대부분 시공·서비스 업체 자료다. 표준 절차서는 찾지 못했다.

---

## 10. 생산관리 일일 지표: move, turn, 재공

**한 줄 요약**: Turn(= move ÷ 재공)은 웨이퍼 한 장이 하루에 몇 단계를 지나는지이고, 공정 단계 수를 Turn으로 나누면 앞으로의 사이클 타임을 미리 짐작할 수 있다.

**쉽게 말하면**: 학생 500명이 있는 15층 건물에서 학생들이 하루 동안 오른 계단 수를 모두 더하면 8,250층이다. 한 명이 하루 평균 16.5층을 오른 셈이다(turn). 15층을 다 오르는 데 하루가 조금 안 걸린다. 내일 오르는 속도가 떨어지면, 꼭대기까지 가는 시간이 늘어날 것을 미리 알 수 있다.

**먼저 알아야 할 개념**
- **Little's Law**: 재공 = 처리량 × 사이클 타임. 어떤 공장이든 평균적으로 성립한다. 1부 3장.
- **move**: 웨이퍼가 공정 단계 하나를 끝낸 횟수. 하루 move가 FAB의 하루 일의 양이다.
- **선행 지표와 후행 지표**: 사이클 타임은 로트가 끝나야 알 수 있는 후행 지표다. Turn은 매일 계산할 수 있어서 미리 알려 주는 선행 지표다.

**현업 내용**
- **Turn = Move ÷ 평균 재공**. FabTime은 하루 단위로 환산한다.
- **앞으로의 사이클 타임 ≈ 공정 단계 수 ÷ Turn**. Turn이 떨어지면 사이클 타임이 늘어날 조기 신호다.
- Turn은 설비 하나보다 **구역이나 FAB 전체**에서 의미가 있다. 설비 하나는 재공이 거의 없어도 move가 많을 수 있다.
- 일일 리포트에는 move(구역별), 재공(구역별, 대기·가공 구분), turn, 납기 준수, 병목 설비 상태를 함께 둔다.

![move와 turn](img/study/10_turns.svg)

**면접에서는 이렇게**: "시뮬레이션 로그로 구역별 move, 재공, turn을 매일 계산하는 리포트를 만들고, turn으로 추정한 사이클 타임이 실제 사이클 타임과 맞는지 Little's Law로 검증했습니다."

**셀프 체크**

<details>
<summary>Q. Turn 공식과 Little's Law는 어떤 관계인가?</summary>

같은 이야기다. Little's Law는 재공 = 처리량 × 사이클 타임이다. 단계 기준으로 쓰면 재공 = (Move ÷ 단계 수) × 사이클 타임이고, 정리하면 사이클 타임 = 단계 수 × 재공 ÷ Move = 단계 수 ÷ Turn이 된다.
</details>

**출처**
- INFICON FabTime, [Forward-Looking Cycle Time Metrics](https://www.inficon.com/ko/소식/forward-looking-cycle-time-metrics) (Turn 공식, 사이클 타임 추정, 조기 신호)
- INFICON FabTime, [Ten Metrics for Fab Health](https://www.inficon.com/en/news/ten-metrics-for-fab-health)
- J. D. C. Little, "A Proof for the Queuing Formula: L = λW", *Operations Research* 9(3), 1961
- 이 프로젝트: [STUDY_GUIDE.md](STUDY_GUIDE.md) 3장(Little's Law), PLAN.md 2장(하루 8,250 move)

---

## 11. 공부 순서 체크리스트

| 시기 (제안) | 공부 | 바로 쓰는 곳 | 확인 방법 |
|---|---|---|---|
| 시작 전 | 0장 공통 기초 개념 | 모든 장 | 0.2절 그림을 보고 "가동률 90%에서 95%로 오르면 대기가 몇 배인가"에 답한다 (9 → 19, 약 2배) |
| ~12/13 | 1장 WPH와 Capa | ⓪ A/B 결정 | 지금 모델의 Photo 대수를 WPH 100, 150, 190으로 손계산해 본다 |
| ~12/31 | 2~4장 E10·OEE·PM | R3-7, R3-3 2부 | R3-2 결과에서 Photo 고장 시간이 얼마인지 찾아보고, 하위 상태로 나누면 무엇을 알 수 있을지 적는다 |
| ~1/17 | 5~7장 SPC·FDC·이벤트 | R3-4b, R3-6, R3-5 | 식각 반사 전력 WE1 알람의 OCAP 단계를 직접 4개 써 본다 |
| ~2/7 | 8~9장 레이아웃·셋업 | R4-3, R4-4 | R4-2 배치도를 ballroom으로 다시 그려 보고 반송 횟수를 센다 |
| ~2/7 | 10장 move·turn | R4-5 | 시뮬레이션 로그로 하루 move와 turn을 계산해 사이클 타임과 맞는지 본다 |

공부하면서 직접 해 본 것은 [DECISIONS.md](DECISIONS.md) 4장 "직접 검증한 것"에 적는다. 경험기술서에 쓸 수 있는 근거가 된다.
