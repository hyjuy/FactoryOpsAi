# FactoryOps AI 학습 가이드 2부: 갱신된 계획을 위한 공부

최종 수정: 2026-12-04 · 계획: [PLAN.md](PLAN.md) 4.2 · 실무 점검: [PRACTICE_REVIEW.md](PRACTICE_REVIEW.md) · 1부(기초): [STUDY_GUIDE.md](STUDY_GUIDE.md) · 공정: [PROCESS_CARDS.md](PROCESS_CARDS.md)

1부는 FAB 구조, 사이클 타임, Capa, E10 기본 상태, Q-time, 배치, 디스패칭을 다뤘다. 2부는 [PRACTICE_REVIEW.md](PRACTICE_REVIEW.md)에서 "흉내" 또는 "부분 반영"으로 판정된 곳을 **실무 방식으로 고치기 위해 알아야 할 것**만 모았다. 계획 순서대로 공부하면 각 작업을 시작할 때 필요한 지식이 준비된다.

![계획 순서와 공부 주제](img/study/00_map.svg)

각 장의 구성: **왜 필요한가**(계획의 어느 작업) → **핵심** → **그림** → **공식과 예** → **셀프 체크** → **출처**

> **그림과 숫자에 대해.** 그림은 이 문서를 위해 그린 개념도다. 그림 아래에 출처가 있는 값과 설명용 가정값을 구분해 적었다. SEMI 표준 원문은 유료라 직접 읽지 못했고, 표준을 인용한 업계 자료로 확인했다.

## 목차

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

## 1. WPH와 Capa 계산

**왜 필요한가**: ⓪에서 처리 시간을 A안(유지하고 밝힘)과 B안(WPH 기반으로 다시 만듦) 중 하나로 정해야 한다. 어느 쪽이든 면접에서 "노광기 WPH가 얼마인데 왜 로트당 65분인가"라는 질문에 답할 수 있어야 한다.

**핵심**
- 설비 능력은 **WPH(시간당 웨이퍼 수)**로 말한다. 설비 회사가 공개하는 WPH는 최고 조건의 값이다. 실제 생산에서는 레티클 교체, 정렬, 첫 장 확인, 반송 대기 때문에 더 낮다.
- 로트 시간은 **고정 시간 + 25장 ÷ WPH**로 나눠 본다. 고정 시간이 크면 로트가 작을수록 손해가 커진다.
- 정적 Capa 모델의 입력은 **계획 가동률, 순수 설비 시간(raw tool time), 부하 상한(plan load limit), 레시피 전용**이다. 순수 설비 시간에는 정지, 샘플링, 시험, 재작업을 넣지 않는다. 그것들은 비효율로 따로 본다.
- 정적 모델은 가동률만 알려 주고 사이클 타임은 알려 주지 않는다. 그래서 시뮬레이션이나 대기 행렬 모델로 사이클 타임을 확인한다. 이 프로젝트의 시나리오 1이 이 구성이다.

![로트 처리 시간 비교](img/study/01_wph.svg)

**공식과 예**

```
필요 대수 = 하루 부하(장) ÷ (24h × 가용률 × 부하 상한 × 실제 WPH)

예: 하루 노광 1,650장, 가용률 0.85, 부하 상한 0.90, 실제 WPH 100(가정)
    1대가 하루 처리 = 24 × 0.85 × 0.90 × 100 = 1,836장 → 1대면 충분
지금 모델: 로트당 65분 ≈ 23 WPH → 1대 하루 약 420장 → 4대 필요 (가동률 86%)
```

**셀프 체크**

<details>
<summary>Q1. 설비 회사가 공개한 WPH를 그대로 Capa 계산에 쓰면 왜 안 되나?</summary>

공개 WPH는 최고 조건(같은 레시피 연속, 반송 대기 없음)의 값이다. 실제로는 로트마다 고정 시간(레티클 교체, 정렬)이 붙고, 트랙이나 반송이 노광기를 기다리게 한다. 실제 WPH를 쓰거나, 고정 시간 + 25 ÷ WPH로 나눠 계산해야 한다.
</details>

<details>
<summary>Q2. 정적 Capa 모델만으로 증설을 정하면 무엇을 놓치나?</summary>

사이클 타임이다. 가동률 85%와 95%는 정적 모델에서는 둘 다 "능력 안"이지만 대기는 크게 다르다(Operating Curve). 그래서 부하 상한을 두거나 시뮬레이션으로 확인한다.
</details>

**출처**
- ASML, [TWINSCAN NXT:2000i](https://www.asml.com/products/duv-lithography-systems/twinscan-nxt2000i) (최고 생산성 하루 4,600장), [NXT:2050i](https://www.asml.com/products/duv-lithography-systems/twinscan-nxt2050i) (시간당 295장)
- Winter Simulation Conference 2019, [정적 Capa 계획 입력값](https://www.informs-sim.org/wsc19papers/221.pdf) (계획 가동률, 순수 설비 시간, 부하 상한, 레시피 전용)
- Winter Simulation Conference 1998, [정적 모델의 한계와 여유 Capa 10~30%](https://www.informs-sim.org/wsc98papers/136.PDF)
- Winter Simulation Conference 2018, [Operating Curve와 유효 처리 시간](https://www.informs-sim.org/wsc18papers/includes/files/310.pdf)
- 이 프로젝트: [FAB_MODEL.md](FAB_MODEL.md) 4.1 (SMT2020에서 가져온 로트당 시간)

---

## 2. E10 하위 상태와 MTTR 분해

**왜 필요한가**: R3-7. 지금은 비계획 정지가 한 덩어리라서 "Photo 수리 시간 11.8시간 중 무엇이 길까"를 모른다. 그런데도 "예비 부품 상주"를 권고했다. 하위 상태로 나누면 권고에 근거가 생긴다.

**핵심**
- E10은 시간을 **6개 기본 상태**로 나눈다: 생산, 대기, 엔지니어링, 계획 정지, 비계획 정지, 비계획 시간(NonScheduled).
- 그 아래에 **하위 상태**가 있다. 비계획 정지에는 정비 대기, 수리, 소모품·약액 교체, 규격 밖 투입물, 시설 문제가 있고, 사용자가 하위 상태를 더 정의할 수 있다.
- 실무에서는 "부품 대기 중인 설비 수" 같은 지표를 하위 상태나 사유 코드로 센다.
- MTTR뿐 아니라 **수리 시간의 변동**도 사이클 타임에 중요하다. 평균이 같아도 가끔 아주 긴 고장이 대기를 크게 만든다.
- MTBF는 **생산 시간 기준(MTBFp)**으로도 본다. 바쁜 설비와 한가한 설비를 공정하게 비교하려는 것이다.

![E10 상태와 MTTR 분해](img/study/02_e10_mttr.svg)

**공식과 예**

```
MTTR = 비계획 정지 시간 합 ÷ 고장 횟수
     = 정비 대기 + 부품 대기 + 수리 + 검증 (각각의 평균)
MTBF(달력)  = 가동 가능 시간 ÷ 고장 횟수     ← 지금 API
MTBFp       = 생산 시간 ÷ 고장 횟수            ← E10 생산 시간 기준
```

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

**왜 필요한가**: R3-7에서 정의를 E79에 맞춘다. 면접에서 "OEE를 어떻게 계산했나"를 물으면 표준 이름으로 답해야 한다.

**핵심**
- SEMI E79는 OEE를 **가용 효율, 운전 효율, 속도 효율, 품질 효율**로 나눈다. 운전 효율 × 속도 효율을 성능 효율이라 부른다.
- **가용 효율 = E10 가동 시간 ÷ 전체 시간**이다. 가동 시간 = 생산 + 대기 + 엔지니어링.
- 속도 효율은 "실제로 쓴 생산 시간 중 이론 속도로 일했다면 필요했을 시간의 비율"이다. 배치 덜 참, 짧은 정지, 느린 처리가 여기서 드러난다.
- R3-2는 이 구조를 이미 따른다. 엔지니어링 처리만 다르다.

![OEE 분해](img/study/03_oee.svg)

**셀프 체크**

<details>
<summary>Q. 설비가 일이 없어서 놀고 있는 시간(대기)은 OEE의 어느 손실인가?</summary>

운전 효율 손실이다. 설비는 가동 가능(가용 효율에는 포함)하지만 생산하지 않았다. 병목이 아닌 설비는 대기가 많은 것이 정상이므로, OEE는 병목 설비에서 가장 의미가 크다.
</details>

**출처**
- SEMI, [E79 사양 소개](https://store-dev2.semi.org/products/e07900-semi-e79-specification-for-definition-and-measurement-of-equipment-productivity)
- INFICON, [What Do We Mean When We Refer to Tool Availability?](https://www.inficon.com/en/news/what-do-we-mean-when-we-refer-to-tool-availability) (E79 가용 효율 = E10 가동 시간)
- 이 프로젝트: [R3_OEE_LOSS.md](scenarios/R3_OEE_LOSS.md)

---

## 4. 카운터 기준 PM과 상태 기준 PM

**왜 필요한가**: R3-3 2부. 상태 기준 PM이 나은지 보려면 비교 대상이 **실무 기준선(카운터 기준)**이어야 한다. 달력 기준과 비교하면 허수아비 비교다.

**핵심**
- 챔버 세정 PM은 **처리 웨이퍼 수 또는 RF 누적 시간** 중 먼저 기준을 넘는 쪽으로 건다. 특허 예시로 RF 약 100시간마다, 또는 일정 웨이퍼 수마다다.
- PM 주기(MTBPM)는 설비 회사 권고값에서 시작한다. 생산 영향이 적은 때에 할 수 있도록 **허용 창**을 둔다.
- PM 뒤에는 시즈닝과 시험 웨이퍼 검증을 한다. 부품을 꺼내 닦는 습식 세정은 24시간을 넘기도 한다.
- 상태 기준 PM은 센서(반사 전력, DC bias, 식각 속도)가 나빠지는 신호로 PM을 건다. R3-3 1부의 실측 데이터에서 로트 안 drift와 DC bias 추세가 그 신호였다.

![PM 기준 비교](img/study/04_pm.svg)

**공식과 예**

```
카운터 PM 시점 = RF 누적 ≥ 기준 × (0.9 ~ 1.1) 인 구간에서 생산 영향이 적은 때
비교 항목      = 가동률, 재공, PM 횟수, PM 직전 불량(덜 깎임 등)
```

**셀프 체크**

<details>
<summary>Q. 상태 기준 PM이 카운터 기준보다 PM 횟수를 늘릴 수도 있나?</summary>

있다. drift가 빠른 챔버는 카운터 기준보다 일찍 알람이 울린다. 상태 기준의 장점은 횟수를 줄이는 것만이 아니라, **필요할 때 하는 것**이다. 늦은 PM으로 생기는 불량과 이른 PM으로 생기는 정지를 함께 비교해야 한다.
</details>

**출처**
- 카운터 기준 세정 스케줄: [특허 US6168672](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6168672) (웨이퍼 수와 RF 시간 중 먼저 넘는 쪽), [특허 US7135412](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7135412) (RF 약 100시간 예)
- PM 허용 창과 설비 회사 권고 MTBPM: [특허 US7444200](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7444200)
- 습식 세정 PM 시간: [특허 US6499492](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6499492)
- 이 프로젝트: [R3_FDC_SPC.md](scenarios/R3_FDC_SPC.md) 5장(drift 근거), [PROCESS_CARDS.md](PROCESS_CARDS.md) 4장(식각 소모품과 PM)

---

## 5. SPC 이탈 뒤의 흐름: OCAP, 설비 정지, 로트 보류

**왜 필요한가**: R3-4b. 지금 API는 알람을 띄우고 사람이 닫을 뿐이다. 실무의 SPC는 **이탈하면 설비와 로트를 멈추고, 정해진 절차로 확인한 뒤 푼다**.

**핵심**
- **관리 한계와 규격 한계는 다르다.** 관리 한계(±3σ)는 공정이 평소 움직이는 범위로 데이터에서 정한다. 규격 한계는 제품이 받아들일 수 있는 범위로 설계가 정한다. 관리 한계를 넘었다는 것은 "불량"이 아니라 "평소와 다르다"는 뜻이다. 그래서 불량이 나기 전에 잡을 수 있다.
- **OCAP**(Out-of-Control Action Plan): 이탈마다 미리 정한 점검 체크리스트. 공정 단계별로 ID가 있다. 종이에서 시스템으로 옮겨 왔다.
- **자동 처분**: SPC·FDC 시스템이 MES와 연결되어 로트 보류, 웨이퍼 보류, 설비 정지를 건다.
- 관리 한계는 **레시피(단계)별**로 따로 둔다. 레시피마다 압력과 전력이 다르기 때문이다. 실제 공장은 설비보다 **챔버·웨이퍼** 단위로 움직인다.

![SPC와 OCAP 흐름](img/study/05_spc_ocap.svg)

**셀프 체크**

<details>
<summary>Q1. 관리 한계를 넘었지만 규격 안이면 로트를 보류해야 하나?</summary>

보통 보류하고 확인한다. 관리 이탈은 공정이 바뀌었다는 신호라서, 같은 원인이 다음 로트에서는 규격 밖 불량이 될 수 있다. 보류된 로트는 계측 결과로 진행, 재작업, 폐기를 정한다.
</details>

<details>
<summary>Q2. 설비 정지 시간은 E10에서 어디로 가나?</summary>

설비가 생산할 수 없는 상태이므로 정지 시간이다. 원인이 공정 이상이면 비계획 정지, 검증 웨이퍼 시간은 하위 상태(검증)로 나눈다. 그래서 SPC 정지는 OEE 가용 손실로 이어진다.
</details>

**출처**
- NIST/SEMATECH, [e-Handbook of Statistical Methods: 관리도](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc3.htm)
- OCAP과 MES 연결: [특허 US6970758](https://patents.google.com/patent/US6970758), 설비 정지·로트 보류·해제: [특허 US6303395](https://patents.google.com/patent/US6303395)
- 종이 OCAP에서 시스템으로: [Applied Materials Nanochip 2019](https://www.appliedmaterials.com/us/en/nanochip-fab-solutions/nanochip-fab-solutions-july-2019/ai-will-enable-next-generation-quality-systems.html)
- 자동 처분(알람, 로트·웨이퍼 보류): [PDF Solutions Exensio Process Control](https://www.sap.com/products/scm/partners/pdf-solutions-inc-exensio-process-control.html) (업체 자료)
- 이 프로젝트: R3-4 API의 WE 규칙 정의(`src/FactoryOps.Api/Spc/WesternElectricRules.cs`)

---

## 6. FDC: trace, 단계 창, 다변량

**왜 필요한가**: R3-4b(관리 한계에 레시피·단계 키 추가)와 R3-3(다변량 확장). R3-3 1부는 이미 단계 창 방식으로 했다. 왜 그렇게 해야 하는지 설명할 수 있어야 한다.

**핵심**
- 설비는 웨이퍼 한 장 처리 동안 센서값을 초당 여러 번 기록한다(trace).
- trace를 **레시피 단계별 창**으로 나누고, 창 안에서 평균, 표준편차, 최소, 최대, 기울기, 적분 같은 요약값을 낸다. 웨이퍼 한 장이 항목별 숫자 몇 개가 되고, 관리도에 한 점이 된다.
- 창을 정하는 일은 대부분 사람이 하고, FDC에서 비용이 큰 일 중 하나로 꼽힌다.
- 항목 하나씩 보는 것(단변량) 외에 여러 항목을 함께 보는 **Hotelling T², PCA**(다변량)를 쓴다. 항목 하나하나는 정상이어도 조합이 이상한 경우를 잡는다.

![FDC 단계 창](img/study/06_fdc.svg)

**셀프 체크**

<details>
<summary>Q. 공정 전체 평균을 쓰면 왜 안 되나?</summary>

안정화 단계와 주 식각 단계는 압력과 전력이 전혀 다르다. 전체 평균은 단계 길이가 조금만 바뀌어도 크게 흔들리고, 정작 중요한 주 식각 단계의 작은 변화를 묻어 버린다.
</details>

**출처**
- 단계 창과 수동 창 정의의 비용: [특허 US11687439 (자동 창 생성)](https://patents.google.com/patent/US11687439)
- 요약 통계 종류와 다변량(T², PCA): [BISTel eFDC 데이터시트](https://origin-www.synopsys.com/content/dam/synopsys/silicon/datasheets/bistel-efdc.pdf) (업체 자료)
- 이 프로젝트: [R3_FDC_SPC.md](scenarios/R3_FDC_SPC.md) 2장(SF6 단계 창), [PROCESS_CARDS.md](PROCESS_CARDS.md) 4장(식각 센서 목록)

---

## 7. 설비 이벤트와 데이터 수집 (SECS/GEM, EDA)

**왜 필요한가**: R3-6. 지금은 상태 값("Productive")을 직접 써 넣는다. 실제 설비는 상태가 아니라 **이벤트**를 보내고, 호스트가 상태를 판단한다.

**핵심**
- **SECS/GEM**: 설비와 호스트가 주고받는 표준. 설비는 **수집 이벤트**(고유 ID, CEID)로 "무엇을 하고 있는지" 알린다. 호스트가 이벤트에 **보고서**(데이터 변수, 상태 변수)를 연결해 두면 이벤트와 함께 값이 온다. 메시지 예: S2F33 보고서 정의, S6F11 이벤트 보고.
- **알람**: GEM은 알람마다 **발생과 해제 두 개의 이벤트**를 요구한다. 알람 시간 = 해제 시각 − 발생 시각.
- **EDA (Interface A, SEMI E134)**: 고속 센서 데이터용. 클라이언트가 **수집 계획(DCP)**을 정의하고 활성화하면, 설비가 보고서를 계속 보낸다. 계획에는 trace, 이벤트, 예외를 넣을 수 있다.
- **E116**: 설비 상태를 자동으로 추적해 E10 상태로 연결하는 표준.

![설비 이벤트와 상태 판단](img/study/07_events.svg)

**셀프 체크**

<details>
<summary>Q. 이벤트로 상태를 판단하면 직접 쓰는 것보다 무엇이 좋은가?</summary>

사람 기록의 누락·지연이 없고, 모든 설비에 같은 규칙이 적용된다. 판단 규칙 자체를 검증할 수 있다(예: 처리 완료 뒤 다음 시작까지 = 대기). 대신 이벤트 누락과 시각 오류를 잡는 데이터 품질 검사가 필요하다.
</details>

**출처**
- Cimetrix, [SECS/GEM 용어](https://www.cimetrix.com/secs-gem-terminology)
- Cimetrix 블로그(PDF Solutions 재게시), [GEM 수집 이벤트](https://ja.pdf.com/secs-gem-series-gem-collection-events), [GEM 알람](https://ja.pdf.com/secs-gem-series-alarms)
- Cimetrix, [SEMI E134 (EDA 수집 계획)](https://cimetrix.com/semi-e134)
- SEMI, [E10과 E116의 연결](https://www.semi.org/en/update-semi-e10-and-future-semi-equipment-performance-and-productivity-standards)

---

## 8. bay/chase와 ballroom, 통합 OHT

**왜 필요한가**: R4-3. R4-2는 bay/chase 하나만 모델링했다. 실무 설계에서는 두 방식을 비교한다.

**핵심**
- **bay/chase**: 설비 앞(로드 포트)은 깨끗한 베이, 뒤는 청정도가 낮은 chase. 벽으로 나뉜다. 정비가 쉽고 베이가 깔끔하다.
- **ballroom**: 베이와 chase 사이 벽을 없앤 큰 방. 배치가 유연하다. 대신 넓은 공간 전체의 공기를 깨끗하게 해야 한다.
- 가운데 spine에 interbay 반송을 두고 양옆에 베이를 붙이는 설계는 300mm 시제품 설계에도 쓰였다.
- **통합 OHT**: 베이 안과 베이 사이를 OHT 한 레일망으로 잇는다. 설비 간 이동이 반송 3번(베이 OHT → 스토커 → spine)에서 2번으로 준다. 계측 설비를 여러 베이가 나눠 쓰기 쉬워진다.
- ballroom이어도 OHT 직선 구간 때문에 설비 앞면은 일렬로 맞춘다.

![bay/chase와 ballroom](img/study/08_layout.svg)

**셀프 체크**

<details>
<summary>Q. 이 프로젝트에서 ballroom이 유리할 수 있는 이유는?</summary>

계측 설비 2대를 세 층의 식각 뒤에 모두 쓰고, 포토 → 식각 → 계측 이동이 잦다. 통합 OHT면 반송 횟수가 줄고, 계측을 포토와 식각 사이에 두는 식의 배치가 가능하다. 다만 포토의 진동·오염 분리(R4-2의 배치 규칙)는 벽 없이 거리와 바닥 구조로 지켜야 한다.
</details>

**출처**
- Semiconductor Digest, [IDC 300mm 시제품 설계 (spine)](https://sst.semiconductor-digest.com/?p=43610), [클린룸 반송 동향](https://sst.semiconductor-digest.com/?p=39635)
- Winter Simulation Conference 2000, [통합 AMHS 비교](https://informs-sim.org/wsc00papers/208.PDF)
- MIT.nano, [Cleanroom Organization: Bay vs. Chase](https://mitnano.mit.edu/node/529)
- 이 프로젝트: [R4_LAYOUT.md](scenarios/R4_LAYOUT.md) (PR #33)

---

## 9. 설비 셋업: 반입부터 양산 이관까지

**왜 필요한가**: R4-4. R3-1은 "Photo 발주 뒤 12개월 가동"을 가정했다. 그 12개월이 무엇으로 이루어지는지 단계로 펼쳐 검증한다. 설비 엔지니어의 셋업 업무 그 자체다.

**핵심**
- 유틸리티(초순수, 가스 분배함 VMB, 배기)가 **연결 준비 완료** 상태가 된 뒤에 설비를 반입하고 연결한다.
- **반입(move-in)**: 반입구에서 클린룸 자리까지 옮기고, 위치를 잡고 수평을 맞춘다. 필요하면 받침대·진동 차단대를 먼저 놓는다.
- **연결(hook-up)**: 설비를 연결점(POC)에 잇는다. 전기, 가스, 진공, 배기. 아래층에 펌프·칠러 같은 보조 설비를 놓고 연결한다.
- **시동·조정(start-up)**: 설비를 설정하고 각 장치가 제대로 도는지 확인한다.
- **검증(qualification)**: 설치·검증 계획에 따라 체크리스트로 승인한다. 시험 웨이퍼로 성능을 확인한다.

![셋업 일정](img/study/09_setup.svg)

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

**왜 필요한가**: R4-5 기본 범위(일일 FAB 리포트). 생산관리 직무 면접에서 가장 기본으로 묻는 지표다.

**핵심**
- **Move**: 웨이퍼가 한 공정 단계를 끝낸 횟수. 하루 처리량의 기본 단위다.
- **Turn = Move ÷ 평균 재공**: 웨이퍼 한 장이 하루에 몇 단계를 지나나. FabTime은 하루 단위로 환산한다.
- **앞으로의 사이클 타임 ≈ 공정 단계 수 ÷ Turn**. Turn이 떨어지면 사이클 타임이 늘어날 조기 신호다.
- Turn은 설비 하나보다 **구역이나 FAB 전체**에서 의미가 있다.

![move와 turn](img/study/10_turns.svg)

**셀프 체크**

<details>
<summary>Q. Turn 공식과 Little's Law는 어떤 관계인가?</summary>

같은 이야기다. Little's Law는 재공 = 처리량 × 사이클 타임이다. 단계 기준으로 쓰면 재공 = (Move ÷ 단계 수) × 사이클 타임이고, 정리하면 사이클 타임 = 단계 수 × 재공 ÷ Move = 단계 수 ÷ Turn이 된다.
</details>

**출처**
- INFICON FabTime, [Forward-Looking Cycle Time Metrics](https://www.inficon.com/ko/소식/forward-looking-cycle-time-metrics) (Turn 공식, 사이클 타임 추정, 조기 신호)
- INFICON FabTime, [Ten Metrics for Fab Health](https://www.inficon.com/en/news/ten-metrics-for-fab-health)
- 이 프로젝트: [STUDY_GUIDE.md](STUDY_GUIDE.md) 3장(Little's Law), PLAN.md 2장(하루 8,250 move)

---

## 11. 공부 순서 체크리스트

| 시기 (제안) | 공부 | 바로 쓰는 곳 | 확인 방법 |
|---|---|---|---|
| ~12/13 | 1장 WPH와 Capa | ⓪ A/B 결정 | 지금 모델의 Photo 대수를 WPH 100, 150, 190으로 손계산해 본다 |
| ~12/31 | 2~4장 E10·OEE·PM | R3-7, R3-3 2부 | R3-2 결과에서 Photo 고장 시간이 얼마인지 찾아보고, 하위 상태로 나누면 무엇을 알 수 있을지 적는다 |
| ~1/17 | 5~7장 SPC·FDC·이벤트 | R3-4b, R3-6, R3-5 | 식각 반사 전력 WE1 알람의 OCAP 단계를 직접 4개 써 본다 |
| ~2/7 | 8~9장 레이아웃·셋업 | R4-3, R4-4 | R4-2 배치도를 ballroom으로 다시 그려 보고 반송 횟수를 센다 |
| ~2/7 | 10장 move·turn | R4-5 | 시뮬레이션 로그로 하루 move와 turn을 계산해 사이클 타임과 맞는지 본다 |

공부하면서 직접 해 본 것은 [DECISIONS.md](DECISIONS.md) 4장 "직접 검증한 것"에 적는다. 경험기술서에 쓸 수 있는 근거가 된다.
