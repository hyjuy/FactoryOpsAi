# 실무 반영 점검: 각 단계가 실제 업무 방식인가, 흉내인가

최종 수정: 2026-12-04 · 계획: [PLAN.md](PLAN.md) · 결정 기록: [DECISIONS.md](DECISIONS.md)

포트폴리오의 문장은 "**무엇을 고려해서 설계했고 → 무엇을 만들었고 → 어떤 결과를 얻었다**"여야 한다. 이 문서는 단계마다 다음 세 가지를 확인한다.

1. **실무에서는** 이 일을 어떻게 하나 (표준, 논문, 업계 자료. 출처는 끝에)
2. **이 프로젝트는** 어떻게 했나 (코드와 문서 기준)
3. **판정**: 실무 반영 / 부분 반영 / 흉내. 흉내나 부분 반영이면 무엇을 고쳐야 실무 문장이 되는지

> **출처의 한계.** SEMI 표준(E10, E79, E116, E134) 원문은 유료라 직접 읽지 못했다. 표준을 인용한 업계 자료(INFICON FabTime, Cimetrix), 특허, 학회 논문(Winter Simulation Conference)으로 확인했다. 아래 판정은 그 수준의 근거다.

## 0. 요약

| 단계 | 판정 | 가장 큰 차이 |
|---|---|---|
| **처리 시간과 설비 대수 (모델 전체)** | **흉내 (가장 시급)** | 포토 로트당 65분은 웨이퍼 시간당 약 23장이다. 최신 노광기는 하루 4,600장(시간당 약 190장)을 처리한다. 이 3층 구간의 노광 부하(하루 1,650장)는 실제로는 노광기 1대면 된다. 대수, CAPEX, 웨이퍼당 원가, 면적의 **절대값**이 실제와 맞지 않는다 |
| E10 상태 기록 (API) | 부분 반영 | 6개 기본 상태만 있다. 하위 상태(수리 대기, 부품 대기, 수리 중)가 없어 MTTR을 나눌 수 없다. 그런데 R3-2는 "원격 진단, 예비 부품"을 권고했다. **근거 없는 권고**다 |
| SPC 알람 (R3-4) | 부분 반영 | 알람 → 확인 → 닫기만 있다. 실무의 핵심인 **OCAP(미리 정한 조치 절차)과 설비 사용 정지·로트 보류**가 없다. 관리 한계도 레시피·단계·챔버 구분 없이 설비 단위다 |
| FDC 1부 (BOSCH 실데이터) | 실무 반영 | 레시피 단계 창(SF6 단계) 요약, 계측 신뢰성 검증, 로트 단위 교차검증 가상 계측. 다변량(T², PCA)은 없음 |
| PM (시나리오 3) | 부분 반영 | 엇갈림 일정은 실무와 같다. 하지만 SMT2020에 있던 **웨이퍼 수 기준 PM을 달력 기준으로 바꿨다**. 실제보다 단순해졌다. PM 뒤 검증(시즈닝, 시험 웨이퍼) 시간도 없다 |
| Capacity·Operating Curve (시나리오 1) | 실무 반영 (구조) | 정적 Capa 모델(가동 가능 시간, 부하 상한) + 시뮬레이션으로 사이클 타임 확인은 실무 방식이다. 설비 전용(레이어별 노광기 지정)은 없다 |
| 사이클 타임 분해 (시나리오 2) | 실무 반영 | X-factor, Little's Law, 대기 원인 분해 |
| 디스패칭·Q-time (시나리오 4) | 부분 반영 | 규칙 비교와 Q-time 투입 제어는 실무에 있다. RTD의 우선순위 계층(핫 로트), 셋업 회피(레티클)는 없다 |
| 배치 (시나리오 5) | 실무 반영 | 최소 배치 크기와 전환 기준. look-ahead 배치는 없다 |
| 데이터 수집·파이프라인 | 부분 반영 | 출처·RunId 표시, 멱등 적재, 세 출처 대조는 실무 품질 관리다. 실무는 설비 이벤트(SECS/GEM, EDA 수집 계획)에서 상태를 **자동으로** 만든다. 이 프로젝트는 상태를 직접 써 넣는다 |
| OEE 손실 (R3-2) | 실무 반영 (정의 차이 1건) | E79 구조(가용, 운전, 속도, 품질)를 따른다. E79 가용률은 Engineering을 가동 시간에 넣는데, 이 프로젝트는 정지 쪽에 넣었다(모델에서 0시간이라 숫자는 같음) |
| 투자 (R3-1) | 부분 반영 | NPV, 회수 기간, 감가상각, 발주 시점은 실무 방식이다. 처리 시간 문제 때문에 대수와 원가 절대값이 틀어진다 |
| 레이아웃 (R4-2) | 부분 반영 | bay/chase + 가운데 spine은 300mm 시제품 설계에도 쓰인 구조다. 실무에서 함께 검토하는 **ballroom 배치와 통합 OHT**를 비교하지 않았다. 설비 크기는 근거 없는 가정이다 |
| 공정 카드 (R4-1) | 학습 자료 | 설계가 아니라 지식 정리. 다른 단계의 근거로 쓰일 때 가치가 있다 |

**결론**: 분석 방법(통계, 시뮬레이션, 검증)은 대부분 실무 방식이다. **입력값(처리 시간)과 운영 절차(OCAP, 하위 상태, 카운터 PM, 이벤트 기반 수집)**가 흉내에 머물러 있다. 면접관이 가장 먼저 찌를 곳은 처리 시간이다.

---

## 1. 처리 시간과 설비 대수 — 흉내 (가장 시급)

**실무에서는**
- 설비 능력은 **시간당 웨이퍼 수(WPH)**로 말한다. 로트 시간 = 로트 고정 시간(레티클 교체, 정렬, 첫 장) + 25장 ÷ WPH.
- ASML은 NXT:2000i의 최고 생산성을 **하루 4,600장**, NXT:2050i를 **시간당 295장**으로 공개한다.
- 정적 Capa 모델의 입력은 "계획 가동률(uptime), 순수 설비 시간(raw tool time), 부하 상한(plan load limit), 레시피 전용(recipe dedication)"이다(WSC 논문).

**이 프로젝트는**
- SMT2020 벤치마크의 로트당 시간(포토 65분)을 그대로 썼다. 웨이퍼 시간당 약 23장이다.
- 노광 부하는 22로트 × 3층 × 25장 = 하루 1,650장이다. 최고 생산성의 절반만 내도 노광기 1대로 충분하다.
- 그래서 지금 모델은 "실제보다 4~8배 느린 설비를 4대 둔 FAB"이다. 증착·식각도 SMT2020의 로트당 시간을 썼는데, 최신 클러스터 설비의 WPH와 비교하지 않았다(확인 필요).

**영향**: R3-1의 Photo 650억 × 증설 대수, 웨이퍼당 원가 49.4만 원, R4-2의 면적이 모두 이 가정 위에 있다. 상대 비교(어느 그룹이 먼저 막히나, 엇갈림 PM이 나은가)는 구조에서 나오므로 덜 흔들린다.

**고칠 방법 (사용자 결정, DECISIONS.md 2장 #13)**

| 안 | 내용 | 대가 |
|---|---|---|
| A. 유지하고 밝힌다 | "SMT2020 벤치마크 처리 시간. 최신 설비보다 4~8배 느려 대수·금액·면적의 절대값은 축소 모델 기준"을 모든 결과에 적는다 | 하루. CAPEX·원가 숫자는 포트폴리오에서 빼거나 상대값으로만 말해야 한다 |
| **B. WPH 기반으로 다시 만든다 (권장)** | 그룹마다 공개 자료로 WPH와 로트 고정 시간을 정한다. 노광 층 수를 늘리고(예: 3 → 10층) 투입량을 다시 잡아, 노광기 몇 대가 병목인 구조를 실제 숫자로 만든다 | 모든 시나리오를 다시 돌린다(에이전트 기준 며칠~1주). ⓪ 가정값 확정과 같이 하면 한 번에 끝난다 |

B를 하면 "공개 사양(WPH)과 Capa 공식으로 대수를 산정하고, 시뮬레이션으로 병목 가동률과 사이클 타임을 확인했다"는 실무 문장이 된다.

---

## 2. E10 상태 기록과 MTTR — 부분 반영

**실무에서는**
- E10은 6개 기본 상태 아래에 **하위 상태**를 둔다. 비계획 정지에는 정비 대기(maintenance delay), 수리, 소모품·약액 교체, 규격 밖 투입물, 시설 문제가 있다. 사용자 정의 하위 상태도 허용한다.
- FabTime은 "부품 대기 중인 설비 수" 같은 지표를 하위 상태나 사유 코드로 세라고 안내한다. 수리 시간의 **변동**(green-to-green 시간)도 사이클 타임에 중요한 지표로 본다.
- MTBF는 생산 시간 기준(MTBFp)으로도 본다. 바쁜 설비와 한가한 설비를 공정하게 비교하기 위해서다.
- 자동화된 공장에서는 설비가 보내는 이벤트로 상태를 정한다(E116 EPT와 E10 연결).

**이 프로젝트는**
- `EquipmentStates`에 6개 기본 상태만 있다. 고장 기록에 원인(Mechanical, Vacuum…)은 있지만 시간 분해는 없다.
- R3-2와 시나리오 3은 "Photo 수리 시간 단축: 원격 진단, 반송 로봇 예비 부품 상주"를 권고했다. MTTR 중 대기와 실제 수리가 각각 얼마인지 모르면 이 권고의 근거가 없다.

**고칠 것**: 비계획 정지 하위 상태(정비 대기, 부품 대기, 수리, 검증)를 API와 시뮬레이션에 추가한다. 시뮬레이션의 수리 시간을 "엔지니어 도착 대기 + 부품 대기(확률) + 수리 + 검증"으로 나눈다. 그러면 "MTTR 11.8시간 중 X시간이 대기라서 예비 부품 상주가 수리 기술 개선보다 효과가 크다"는 **근거 있는 권고**가 된다.

---

## 3. SPC 알람 — 부분 반영

**실무에서는**
- 관리 이탈(OOC)마다 **OCAP**(미리 정한 조치 체크리스트)가 공정 단계별로 정해져 있다. 종이 OCAP에서 시스템 통합으로 옮겨 왔다.
- SPC·FDC 시스템은 MES와 연결되어 **로트 보류, 웨이퍼 보류, 설비 정지(inhibit)**를 자동으로 건다. 조치와 검증 뒤에 해제한다.
- 한 특허는 "대부분의 SPC는 설비·로트 단위인데, 실제 공장은 **챔버·웨이퍼** 단위"라고 지적한다.
- FDC 요약값은 **레시피 단계별 창**에서 계산하고, 다변량(Hotelling T², PCA)도 쓴다.

**이 프로젝트는**
- 알람에 Open → Acknowledged → Closed 상태와 자유 입력 `Action`이 있다. OCAP, 보류·정지는 없다.
- `SpcLimit`은 (설비, 항목) 단위다. 레시피·단계·챔버 구분이 없다. 실제로는 레시피마다 압력과 전력이 다르므로 한 한계로 볼 수 없다.
- 센서값은 로트당 요약값 1개다. FDC 1부(BOSCH)는 웨이퍼별, 단계 창 요약으로 했으므로 분석 쪽은 실무에 가깝고 API 쪽이 뒤처진다.

**고칠 것** (스마트팩토리 역량의 핵심)
1. **OCAP**: 규칙(WE1~4) × 항목별로 조치 단계를 등록하고, 알람을 닫을 때 단계별 결과를 남긴다.
2. **설비 정지·로트 보류**: WE1(관리 한계 이탈) 알람은 설비를 생산 금지로 바꾸고 E10 상태를 바꾼다. 해당 로트는 보류한다. 해제는 권한 있는 사람이 검증 결과를 적은 뒤에만 한다.
3. 관리 한계 키에 **레시피(또는 단계)**를 추가하고, 챔버 단위를 둘 수 있게 한다.

결과 문장: "SPC 이탈 시 OCAP에 따라 설비를 자동 정지하고 로트를 보류하는 흐름을 만들었다. 정지 시간이 E10 기록에 남아 OEE 손실로 이어진다."

---

## 4. FDC 1부 (BOSCH 실데이터) — 실무 반영

- 단계 창 요약: 플라스마가 켜지고 SF6가 흐르는 단계만 평균 냈다. 실무의 레시피 단계 창 방식과 같다.
- 계측부터 의심: 89점 측정을 같은 날 9점 측정과 대조해 걸렀다. 측정 시스템 분석(MSA)의 사고방식이다.
- 가상 계측: 로트 단위로 빼는 교차검증을 했다. 같은 날 웨이퍼끼리 비슷해서 무작위 분할이면 성능이 부풀려진다는 실무 함정을 피했다.
- 빠진 것: 다변량(T², PCA), OES 스펙트럼. 문서가 한계로 이미 밝혔다. 2부나 추가 작업에서 T²를 넣으면 업계 FDC 소프트웨어(BISTel eFDC 등)가 제공하는 방법과 같아진다.

---

## 5. PM — 부분 반영

**실무에서는**
- 챔버 세정 PM은 **웨이퍼 수 또는 RF 누적 시간** 중 먼저 넘는 쪽으로 건다(특허, 예: RF 약 100시간마다).
- PM 주기(MTBPM)는 설비 회사 권고값에서 시작하고, 생산 영향이 적은 시점에 할 수 있게 **허용 창**을 둔다.
- PM 뒤에는 시즈닝과 검증을 한다. 습식 세정 PM은 24시간을 넘기도 한다.

**이 프로젝트는**
- 엇갈림 PM(같은 그룹 동시 PM 금지)은 실무 규칙과 같다.
- 하지만 SMT2020이 웨이퍼 수 기준으로 둔 증착·식각·세정 PM을 **달력 기준으로 단순화**했다(FAB_MODEL.md 7장). PM 허용 창과 PM 뒤 검증 시간도 없다.

**고칠 것**: R3-3 2부에서 증착·식각 PM을 **웨이퍼 수/RF 시간 카운터**로 바꾸고, 허용 창(예: 카운터의 90~110%)과 PM 뒤 검증 시간을 넣는다. 그 위에서 상태 기준 PM과 비교해야 "카운터 기준 대비 상태 기준이 X% 낫다"는 실무 비교가 된다. 달력 기준과 비교하면 허수아비 비교다.

---

## 6. Capacity, 사이클 타임, 디스패칭, 배치 — 대부분 실무 반영

| 시나리오 | 실무와 같은 점 | 빠진 점 (우선순위 낮음) |
|---|---|---|
| 1 Capacity | 정적 Capa(가동 가능 시간, 부하 상한 90%) + 시뮬레이션으로 사이클 타임 확인. 정적 모델만으로는 사이클 타임을 알 수 없다는 한계를 시뮬레이션으로 메움(WSC 논문과 같은 구성). 여유 Capa 10~30%를 두는 관행과 부하 상한 85~90%가 맞음 | 레시피·설비 전용(중요 층은 같은 노광기로 돌아가야 오버레이가 맞음), WPH 기반 시간(1장) |
| 2 사이클 타임 | X-factor, Little's Law, Operating Curve | — |
| 4 디스패칭 | 규칙 비교, Q-time 앞 단계 투입 제어 | RTD 우선순위 계층(핫 로트), 레티클 셋업 회피 |
| 5 배치 | 최소 배치 크기와 전환 기준 | 곧 도착할 로트를 기다리는 look-ahead 배치 |

---

## 7. 데이터 수집 — 부분 반영

**실무에서는**
- 설비와 호스트는 SECS/GEM(GEM300)으로 이벤트, 알람, 레시피를 주고받는다. 고속 센서 데이터는 **EDA(Interface A, E134)**로 받는다. 클라이언트가 **수집 계획(DCP)**을 정의하고 활성화하면 설비가 보고서를 계속 보낸다.
- 설비 상태(E10)는 설비 이벤트에서 자동으로 판단한다(E116).

**이 프로젝트는**
- REST 대량 적재, 출처·RunId, 멱등성, 세 출처 대조. 데이터 품질 관리는 실무 수준이다.
- 상태를 "Productive" 같은 E10 값으로 직접 써 넣는다. 설비가 보내는 것은 상태가 아니라 이벤트다.

**고칠 것**: R3-6 실시간 시뮬레이터를 **설비 이벤트를 보내는 쪽**으로 설계한다(예: `ProcessStarted`, `ProcessCompleted`, `AlarmSet`, `AlarmCleared`, `PMStarted`). 서버가 이벤트로 E10 상태를 판단한다. 센서는 수집 계획(항목, 주기, 트리거)을 등록하고 그대로 보낸다. 실제 SECS/GEM 프로토콜은 구현하지 않고 메시지 구조만 따른다. 결과 문장: "설비 이벤트로 E10 상태를 자동 판단하는 규칙을 만들고, 수동 기록과 비교해 상태 시간 차이를 확인했다."

---

## 8. OEE (R3-2) — 실무 반영, 정의 1건 수정

- E79는 OEE를 가용 효율, 운전 효율, 속도 효율, 품질 효율로 나눈다. R3-2는 P = 운전 효율 × 속도 효율로 같은 구조다.
- E79 가용 효율 = E10 총 가동 시간 = (생산 + 대기 + **엔지니어링**) ÷ 전체다. `r3_oee.py`는 Engineering을 `other_down_h`에 넣었다. 모델에서 Engineering 시간이 0이라 숫자는 같지만, 정의를 E79에 맞추고 용어를 E79 이름으로 바꾼다.

---

## 9. 투자 (R3-1) — 부분 반영

- NPV, 회수 기간, 정액 감가상각, 계약금·잔금, 발주 리드타임, 손익분기 공헌이익, "되돌릴 수 없는 결정은 무엇인가"는 실무 투자 검토의 틀이다.
- 대수와 원가의 절대값은 1장 문제를 그대로 물려받는다. 1장을 B안으로 고치면 다시 계산한다.

---

## 10. 레이아웃 (R4-2) — 부분 반영

**실무에서는**
- 300mm FAB 설계에는 bay/chase와 **ballroom**(베이와 chase 사이 벽이 없는 큰 방) 두 방식이 있다. 가운데 spine에 interbay 반송을 두고 양옆에 베이를 붙이는 설계는 300mm 시제품 설계(IDC)에도 쓰였다.
- **통합 OHT**(베이 안·사이를 하나의 OHT로)를 쓰면 설비 간 이동이 반송 3번에서 2번으로 준다. 계측 설비를 두 베이가 나눠 쓰는 식의 유연한 배치가 가능해진다.
- ballroom이어도 OHT 직선 구간 때문에 설비 앞면은 일렬로 맞춘다.

**이 프로젝트는**
- bay/chase + spine 하나만 모델링했다. 설비 크기는 공개 사양이 없는 가정이다.

**고칠 것**: R4-3에서 대안을 **bay/chase + 분리 OHT** 대 **ballroom + 통합 OHT**로 잡고, 면적과 반송 횟수·거리를 비교한다. 결과 문장: "두 배치 방식을 면적, 반송 횟수, 증설 유연성으로 비교해 X를 선택했다."

---

## 11. 고칠 일 우선순위

| 순위 | 고칠 일 | 연결 작업 | 이유 |
|---|---|---|---|
| 1 | 처리 시간 현실화 결정 (1장 A/B) | ⓪ 가정값 확정 | 모든 절대값의 바탕. 면접에서 가장 먼저 물어봄 |
| 2 | 카운터 기준 PM + 허용 창 + PM 뒤 검증 | R3-3 2부 | 상태 기준 PM 비교의 올바른 기준선 |
| 3 | OCAP, 설비 정지·로트 보류, 레시피별 관리 한계 | R3-4 보강 (새 항목 R3-4b) | 스마트팩토리 실무의 핵심 흐름 |
| 4 | 이벤트 기반 상태 판단, 수집 계획 | R3-6 설계 변경 | "상태를 써 넣는" 흉내를 없앰 |
| 5 | E10 하위 상태와 MTTR 분해 | 새 항목 R3-7 | R3-2·시나리오 3 권고의 근거 |
| 6 | ballroom + 통합 OHT 대안 | R4-3 | 레이아웃 비교의 실무 대안 |
| 7 | OEE 정의(Engineering) | R3-2 소수정 | 정의 정합 |
| 8 | 설비 전용, RTD 계층, look-ahead 배치 | 선택 | 보조 역량 |

## 출처

- SEMI E10 사양 소개: [SEMI Store](https://store-us.semi.org/products/e01000-semi-e10-specification-for-definition-and-measurement-of-equipment-reliability-availability-and-maintainability-ram-and-utilization), [E-RAMP 개정 소식](https://www.semi.org/en/standards-watch-2021March/e-ramp-standard-updated)
- E10 하위 상태 목록(정비 대기, 수리, 소모품 교체, 규격 밖 투입물, 시설): E10을 다룬 특허 검색 결과에서 확인. [E10 reporting tool (US5740429)](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/5740429), [웨이퍼 FAB 데이터 수집 (US6952656)](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6952656). 어느 특허의 문장인지는 원문으로 다시 확인 필요
- MTTR, 하위 상태, 수리 시간 변동: [INFICON FabTime, Tracking the Right Equipment Reliability Metrics](https://www.inficon.com/ko/소식/tracking-the-right-equipment-reliability-metrics), [FabTime 뉴스레터 10.03](https://inficon.com/media/11305/download/FabTimeNewsletter10.03.pdf)
- E79 가용 효율 정의: [INFICON, What Do We Mean When We Refer to Tool Availability?](https://www.inficon.com/en/news/what-do-we-mean-when-we-refer-to-tool-availability), [SEMI E79](https://store-dev2.semi.org/products/e07900-semi-e79-specification-for-definition-and-measurement-of-equipment-productivity)
- OCAP과 자동 처분(보류·정지): [특허 US6970758](https://patents.google.com/patent/US6970758), [특허 US6303395](https://patents.google.com/patent/US6303395), [Applied Materials Nanochip 2019](https://www.appliedmaterials.com/us/en/nanochip-fab-solutions/nanochip-fab-solutions-july-2019/ai-will-enable-next-generation-quality-systems.html), [PDF Solutions Exensio Process Control](https://www.sap.com/products/scm/partners/pdf-solutions-inc-exensio-process-control.html)
- FDC 단계 창, 요약 통계, 다변량: [특허 US11687439 (자동 창 생성)](https://patents.google.com/patent/US11687439), [BISTel eFDC 데이터시트](https://origin-www.synopsys.com/content/dam/synopsys/silicon/datasheets/bistel-efdc.pdf)
- 카운터 기준 챔버 세정 PM: [특허 US6168672](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6168672), [특허 US7135412](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7135412), [특허 US7444200](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7444200), 습식 세정 PM이 24시간을 넘는다는 기술: [특허 US6499492](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/6499492)
- 정적 Capa 모델 입력과 한계: [WSC 2019](https://www.informs-sim.org/wsc19papers/221.pdf), [WSC 1998](https://www.informs-sim.org/wsc98papers/136.PDF), [WSC 2018](https://www.informs-sim.org/wsc18papers/includes/files/310.pdf)
- 노광기 생산성: [ASML NXT:2000i](https://www.asml.com/products/duv-lithography-systems/twinscan-nxt2000i), [ASML NXT:2050i](https://www.asml.com/products/duv-lithography-systems/twinscan-nxt2050i)
- 디스패칭·셋업 회피·배치: [FabTime 뉴스레터 6.07](https://www.inficon.com/media/11340/download/FabTimeNewsletter6.07.pdf), [특허 US12451381 (Q-time 스케줄링)](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/12451381)
- EDA(Interface A), 수집 계획: [Cimetrix, SEMI E134](https://cimetrix.com/semi-e134)
- 레이아웃: [Semiconductor Digest, IDC 300mm 설계](https://sst.semiconductor-digest.com/?p=43610), [반송 동향](https://sst.semiconductor-digest.com/?p=39635), [WSC 2000 (통합 AMHS 시뮬레이션으로 검색됨)](https://informs-sim.org/wsc00papers/208.PDF), [MIT.nano Bay vs. Chase](https://mitnano.mit.edu/node/529)
