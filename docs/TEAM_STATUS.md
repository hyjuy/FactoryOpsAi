# FactoryOps AI 팀 공유용 현황과 재개 순서

2026-12-16 검토 기준 · [master fb0e3e6](https://github.com/hyjuy/FactoryOpsAi/commit/fb0e3e685b12cbe4debeb94fb56598583ff55969) · [두 명의 Claude 작업 목록](CLAUDE_TASKS.md)

> 첫 작업은 A의 생산 기준선 재현과 B의 OES 원본 대조다. 두 작업은 바로 병행한다. 27로트는 양품 출하 목표이며 달성 여부는 검증 전이다.

## 무엇을 만들고 있나

생산기술·스마트팩토리 직무 포트폴리오다. 가상 반도체 공장에서 “생산량을 늘리려면 어떤 설비를 먼저 고치거나 늘려야 할까?”를 설비 기록과 시뮬레이션으로 검토한다.

- 웨이퍼 25장이 한 로트다. 세정 → 증착 → 포토 → 식각 → 계측을 같은 설비 그룹에서 세 번 반복한다. 총 15단계, 설비 17대, 하루 22로트 투입이 현재 초안이다.
- Python·SimPy가 운영 기록을 만들고 .NET API가 SQL Server에 저장한다. SQL과 pandas로 원본과 저장 결과를 대조하고 개선안을 비교한다. [기존 검증 기록](DATA_PIPELINE.md)에서는 약 6.2만 건이 일치했다.
- 운영 결과는 합성 데이터다. [BOSCH 식각 분석](scenarios/R3_FDC_SPC.md) 1부만 공개 실측 데이터(Zenodo 17122442)를 사용했다. 아래 수치는 기존 실험 기록이며 실제 공장의 실적이나 투자 견적이 아니다.

## 어디까지 됐나

| 영역 | 현재 가능한 일 | 남은 일 |
|---|---|---|
| [설비 API](../README.md) | 로그인·권한, 설비 등록, E10 상태별 시간, 고장·예방정비(PM), 평균 고장 간격·수리 시간 조회 | 정비 대기·부품 대기·수리·검증 시간 분리 |
| [운영 분석](PLAN.md) | 생산능력, 대기 시간, 정비 일정, 작업 순서, 세정 배치 비교 | 정비 일정 결론은 초안. 모델 변경 시 영향받는 실험 재검증 |
| 이상 감지 | 센서 일괄 수집, 통계적 공정 관리(SPC) 규칙 WE1~WE4 알람, 식각 데이터 이상 징후 분석 | 상태 기반 PM 비교, 이상 발생 시 조치 절차(OCAP), 설비 정지·로트 보류와 해제 |
| [공정](PROCESS_CARDS.md)·[배치](scenarios/R4_LAYOUT.md) | 5개 설비 그룹의 공정 카드, 클린룸 면적과 증설 자리 계산 | 배치별 반송 거리·시간 비교, 포토 1대 반입부터 양산까지 일정 검증 |
| 실시간 시연 | API와 분석 결과를 개별 확인 가능 | 설비 이벤트 재생, 상태·알람·조치·효율 대시보드, 2~3분 시연 영상 |

[#37 수치 개선 계획](https://github.com/hyjuy/FactoryOpsAi/pull/37)과 [#38 증산·OES 계획](https://github.com/hyjuy/FactoryOpsAi/pull/38)이 병합됐다. 최초 점검 뒤 나머지 일별 파일도 확보했다. 로컬 검증에서 공정 센서와 OES 96장을 연결했고 88장에 깊이 계측값이 있었다. 정렬·깊이 예측 결과는 [오늘 업무 탭](plan-overview.html#oes-work)에서 확인할 수 있다. 실측 OES 요약의 API 적재는 후속 검증 항목이다.

### 2026-12-16 · 공개 식각 OES

B01 원본 검수, B02 시간 정렬, B06 로트 단위 깊이 예측을 로컬에서 검증했다. 결과와 완료 범위는 [Overview의 OES 분석 탭](plan-overview.html#oes-work)에 있다. 시험 적재, 로트 보류·해제, 통합 화면은 후속 검증으로 유지한다.

## 기존 실험에서 배운 것

| 질문 | 현재 가정에서 나온 답 |
|---|---|
| 어디부터 개선할까? | [대기 시간](scenarios/S2_CYCLE_TIME.md)의 86%가 포토·세정·증착에 몰렸다. [설비 효율 손실](scenarios/R3_OEE_LOSS.md) 개선 후보 상위 4개는 모두 포토다. [정비 분석](scenarios/S3_PM.md)은 PM 일정을 분산하고 포토 수리 시간을 줄이자고 제안한다. |
| 작업 순서만 바꿔도 효과가 있나? | [세정 투입과 작업 순서를 조정](scenarios/S4_DISPATCHING.md)하자 세정 후 증착까지 허용 시간 위반율이 1.81% → 0.27%, 납기 준수율이 87.6% → 91.2%로 바뀌었다. [세정 최소 배치](scenarios/S5_BATCH.md)는 현재 부하에서 3로트가 권고안이다. |
| 언제 증설할까? | [생산능력 분석](scenarios/S1_CAPACITY.md)은 하루 24로트 전에 포토·증착 각 1대, 26로트 전에 식각 1대를 제안한다. [투자 분석](scenarios/R3_CAPEX_ROI.md)의 회수 기간 33개월은 하루 27로트 수요 지속과 가정 단가에 민감하다. |
| 공간은 얼마나 필요한가? | [배치 계산](scenarios/R4_LAYOUT.md)상 17대에 1,421㎡, 증설 자리 포함 1,668㎡다. 초기 개략도 1,400㎡와 구분한다. |

## 첫 회의와 인계 순서

**첫 통합 시연은 P1에 진행한다.** [비교 실험 과제](CLAUDE_TASKS.md#compare)에서 A는 기준안과 변경안을 같은 조건으로 계산하고 B는 사용자가 포토 대수를 바꿔 재실행하는 화면을 연결한다. 두 결과의 일별 정상 완료량과 재공을 나란히 보고 CSV로 내려받는 과정까지 검증한다. P2에서 복구시간·배치로 확장하고 P3에서 동기 재생과 A3 보고서 저장을 마친다. 현재 구현 전이다.

| 단계 | Claude A · 생산 모델과 운영 | Claude B · 공정 데이터와 시스템 | 사람이 판단할 것 |
|---|---|---|---|
| P0 | 22로트 기준 재현, 포토 65분 범위와 처리량 대안 | OES 파일 검사, 날짜·웨이퍼 연결표 | 모델 유지 또는 재구성, 양품·납기·평가 기간 |
| P1 | 고장 시간 분해와 긴급 주문 비교 | 실측 출처, 설비 이력, 보류·승인·해제 시험 | 차단 대상 규칙, 해제 권한, Track-in/out 범위 |
| P2 | 예방정비·반송·증설 비용과 생산량 비교 | 같은 평가 로트에서 OES 추가 효과 비교 | 투자 가정과 권고안, 신호 채택 여부 |
| P3 | 이벤트 재생기와 일일 생산 리포트 | 이벤트 처리와 상태·알람 화면 | 대표 수치 재현과 시연 검수 |

기존 축소 모델은 비교용으로 보존한다. 처리량 기반 모델은 검토 후보이며 [결정 기록](DECISIONS.md) 13번에 근거와 선택이 남기 전까지 미확정이다. 포토 처리량이 달라지면 관련 시나리오의 이전 결론을 다시 확인한다.

실제 배정은 [작업 목록](CLAUDE_TASKS.md), 목표일과 전체 범위는 [계획서 4장](PLAN.md)을 참조한다.

## 처음 실행하는 팀원용

저장소 루트에서 시작한다. 새 작업은 최신 master에서 분기한다. 아래 분석 확인은 Docker 없이 가능하다. Python 3.12와 Windows PowerShell 기준이며 가상환경이 있으면 생성 단계는 건너뛴다.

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
