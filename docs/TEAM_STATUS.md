# FactoryOps AI 현재 상태와 다음 순서

2026-12-31 기준 · 혼자 진행 · [계획서](PLAN.md) · [작업별 완료 기준](CLAUDE_TASKS.md) · [결정 기록](DECISIONS.md)

> 하루 양품 27로트는 목표이며, 지금 결과는 모의실험이다. 실제 공장에서 달성했다는 뜻이 아니다.

## 지금 어디인가

"초안"은 계산과 시험은 끝났고 사용자 확인이 남았다는 뜻이다.

| 작업 | 상태 | 문서 |
|---|---|---|
| A01~A08 생산 모델 (기준선, 포토, 고장 복구, 긴급 주문, PM, 증산·투자, 재생기, 비교 실행기) | 초안, 모두 병합 | [요약](scenarios/A_REPORT_2026-12-17.md) |
| B01·B02 식각 원본 검수와 시간 정렬 | 병합 | [B01](scenarios/B01_OES.md) · [B02](scenarios/B02_OES_ALIGNMENT.md) |
| B06 식각 깊이 예측 | 병합. OES를 더해도 좋아지지 않음 | [B06](scenarios/B06_DEPTH_MODEL.md) |
| B03 웨이퍼 값 저장과 재측정 안내 화면 | 검수 완료, 병합 대기 | [PR #65](https://github.com/hyjuy/FactoryOpsAi/pull/65) |
| B08 설정 비교 화면 (P1 범위) | 검수 완료, 병합 대기 | [PR #66](https://github.com/hyjuy/FactoryOpsAi/pull/66) |
| B04 설비·로트 이벤트 저장 | 병합 | [B04](scenarios/B04_EVENTS.md) |
| E05 설비측 분석 결과를 웨이퍼 화면에 연결 | 병합 | [PR #71](https://github.com/hyjuy/FactoryOpsAi/pull/71) |
| B05 로트 보류와 해제 API | 병합 | [B05](scenarios/B05_LOT_HOLD.md), [PR #72](https://github.com/hyjuy/FactoryOpsAi/pull/72) |
| B07 모니터링 화면 | 검수 완료, 병합 대기. 실제 API에는 아직 연결해 보지 않음 | [B07](scenarios/B07_MONITOR.md) |
| 통합 시연 영상 | B07 뒤 | |
| R4-3 반송, R4-4 증설 일정, 상태 기준 PM | 남음 (P2) | [계획서 4.2](PLAN.md) |

## 다음 순서

1. PR #65를 먼저 병합한다. B04가 그 위에서 이어진다. #66은 순서와 상관없다.
2. B04 → B05 → B07 → 통합 시연 순으로 한다.
3. P2(반송, 증설 일정, 상태 기준 PM)는 통합 시연 경로가 이어진 뒤에 한다.

## 사용자가 정할 것

추천은 분석에서 나온 의견이다. 정한 값은 [DECISIONS.md](DECISIONS.md)에 적는다.

| ID | 질문 | 추천 |
|---|---|---|
| D1 | 포토 로트당 65분을 유지할까 | 유지하고, 최신 설비보다 4~8배 느린 값임을 밝힌다. 바꾸면 모든 시나리오를 다시 계산한다 |
| D2 | 납기 합격선과 양품·출하 정의 | 88%, "정상 완료" 기준. 권고안(증설 3대 + 운영 개선)의 평균이 88.0%라 여유는 없다 |
| D3 | 어떤 때 로트를 보류하고 누가 푸는가 | **2027-01-01 확정.** 센서 알람은 경고만 한다. **제품 계측값이 관리 한계를 벗어났을 때만** 보류하고 다시 잰다. 정비 담당이 원인을 기록하면 생산 관리자가 승인해 푼다. 재작업·폐기는 규격을 벗어났을 때만 한다. [모의실험](scenarios/B05_HOLD_RULE.md)에서 6개 기준을 통과했다 |
| D4 | 투자 권고와 OES 채택 여부 | OES는 보류. 27로트 수요를 확인하기 전에는 발주하지 않는다 |

## 일하는 방식

총괄(Claude)이 작업을 서브에이전트에 맡기고, 결과를 직접 다시 실행해 확인한 뒤 PR을 올린다. 병합과 결정은 사용자가 한다. PC 메모리(8GB) 때문에 동시에 두 작업까지만 한다.

## 무엇을 만들고 있나

생산기술·스마트팩토리 직무 포트폴리오다. **중심은 실제 식각 장비 데이터**(공개 자료, 웨이퍼 96장)로 “어떤 웨이퍼를 직접 재야 할까?”에 답하는 일이다. 가상 공장은 “생산량을 늘리려면 어떤 설비를 먼저 고치거나 늘려야 할까?”를 모의실험으로 보는 확장이다. 핵심 결과는 [계획서 첫머리](PLAN.md)에 있다.

아래는 확장(가상 공장)의 조건이다.

- 웨이퍼 25장이 한 로트다. 세정 → 증착 → 포토 → 식각 → 계측을 같은 설비 그룹에서 세 번 반복한다. 총 15단계, 설비 17대, 하루 22로트 투입이 현재 초안이다.
- Python·SimPy가 운영 기록을 만들고 .NET API가 SQL Server에 저장한다. SQL과 pandas로 원본과 저장 결과를 대조하고 개선안을 비교한다. [기존 검증 기록](DATA_PIPELINE.md)에서는 약 6.2만 건이 일치했다.
- 운영 결과는 합성 데이터다. 실측 데이터(Zenodo 17122442)를 쓴 것은 R3-3 1부와 B01·B02·B03·B06이다. 아래 수치는 기존 실험 기록이며 실제 공장의 실적이나 투자 견적이 아니다.

## 가상 공장 실험에서 배운 것

| 질문 | 현재 가정에서 나온 답 |
|---|---|
| 어디부터 개선할까? | [대기 시간](scenarios/S2_CYCLE_TIME.md)의 86%가 포토·세정·증착에 몰렸다. [설비 효율 손실](scenarios/R3_OEE_LOSS.md) 개선 후보 상위 4개는 모두 포토다. [정비 분석](scenarios/S3_PM.md)은 PM 일정을 분산하고 포토 수리 시간을 줄이자고 제안한다. |
| 작업 순서만 바꿔도 효과가 있나? | [세정 투입과 작업 순서를 조정](scenarios/S4_DISPATCHING.md)하자 세정 후 증착까지 허용 시간 위반율이 1.81% → 0.27%, 납기 준수율이 87.6% → 91.2%로 바뀌었다. [세정 최소 배치](scenarios/S5_BATCH.md)는 현재 부하에서 3로트가 권고안이다. |
| 언제 증설할까? | [생산능력 분석](scenarios/S1_CAPACITY.md)은 하루 24로트 전에 포토·증착 각 1대, 26로트 전에 식각 1대를 제안한다. [투자 분석](scenarios/R3_CAPEX_ROI.md)의 회수 기간 33개월은 하루 27로트 수요 지속과 가정 단가에 민감하다. |
| 공간은 얼마나 필요한가? | [배치 계산](scenarios/R4_LAYOUT.md)상 17대에 1,421㎡, 증설 자리 포함 1,668㎡다. 초기 개략도 1,400㎡와 구분한다. |

## 처음 실행할 때

저장소 루트에서 시작한다. 새 작업은 최신 main에서 분기한다. 아래 분석 확인은 Docker 없이 가능하다. Python 3.12와 Windows PowerShell 기준이며 가상환경이 있으면 생성 단계는 건너뛴다.

```powershell
python -m venv ../venv-analysis
../venv-analysis/Scripts/python.exe -m pip install -r analysis/requirements.txt
../venv-analysis/Scripts/python.exe -m pytest analysis
../venv-analysis/Scripts/python.exe analysis/run_sim.py --quick
```

테스트 통과와 짧은 시뮬레이션의 정상 종료를 확인한다. 정식 실험은 [분석 실행 안내](../analysis/README.md)를 따른다.

API는 [README의 Windows 설정](../README.md)에 따라 Docker Desktop과 로컬 환경 변수를 준비한다. 기존 환경 파일은 유지하고 비밀번호를 공유하지 않는다.

```powershell
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:5080/openapi/v1.json | Select-Object -ExpandProperty openapi
```

API와 DB의 실행 상태, OpenAPI 버전 응답을 확인한다. 이후 README의 로그인 예제로 토큰을 발급받아 설비 목록을 조회한다.
