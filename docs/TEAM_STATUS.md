# FactoryOps AI 팀 공유용 현황과 재개 순서

2026-12-16 기준 · [master 7ab463f](https://github.com/hyjuy/FactoryOpsAi/commit/7ab463fe53689392c112df3aaa04f66362b7cd02) · [CI #65 통과](https://github.com/hyjuy/FactoryOpsAi/actions/runs/47298045272)

> 설비 이력을 수집하고 병목과 정비 효과를 분석하는 단계까지 왔다. 센서 알람은 API에서 동작한다. 알람에 따라 설비를 멈추고 조치 후 재가동하는 과정과 실시간 화면은 남아 있다. **첫 회의에서는 포토 처리 시간 65분을 유지할지부터 결정하자.**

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

최근 기능 변경은 [#30 식각 분석](https://github.com/hyjuy/FactoryOpsAi/pull/30), [#32 공정 카드](https://github.com/hyjuy/FactoryOpsAi/pull/32), [#33 레이아웃](https://github.com/hyjuy/FactoryOpsAi/pull/33)이다. #34·#35는 계획과 [학습 가이드 2부](STUDY_GUIDE_2.md) 정리다. 확인 시점에 열린 PR은 없고 이슈 [#9](https://github.com/hyjuy/FactoryOpsAi/issues/9)·[#12](https://github.com/hyjuy/FactoryOpsAi/issues/12)·[#22](https://github.com/hyjuy/FactoryOpsAi/issues/22)는 열려 있다. 여러 단계를 묶은 이슈라서 개별 작업 상태는 [계획서 4장](PLAN.md)과 함께 본다.

## 기존 실험에서 배운 것

| 질문 | 현재 가정에서 나온 답 |
|---|---|
| 어디부터 개선할까? | [대기 시간](scenarios/S2_CYCLE_TIME.md)의 86%가 포토·세정·증착에 몰렸다. [설비 효율 손실](scenarios/R3_OEE_LOSS.md) 개선 후보 상위 4개는 모두 포토다. [정비 분석](scenarios/S3_PM.md)은 PM 일정을 분산하고 포토 수리 시간을 줄이자고 제안한다. |
| 작업 순서만 바꿔도 효과가 있나? | [세정 투입과 작업 순서를 조정](scenarios/S4_DISPATCHING.md)하자 세정 후 증착까지 허용 시간 위반율이 1.81% → 0.27%, 납기 준수율이 87.6% → 91.2%로 바뀌었다. [세정 최소 배치](scenarios/S5_BATCH.md)는 현재 부하에서 3로트가 권고안이다. |
| 언제 증설할까? | [생산능력 분석](scenarios/S1_CAPACITY.md)은 하루 24로트 전에 포토·증착 각 1대, 26로트 전에 식각 1대를 제안한다. [투자 분석](scenarios/R3_CAPEX_ROI.md)의 회수 기간 33개월은 하루 27로트 수요 지속과 가정 단가에 민감하다. |
| 공간은 얼마나 필요한가? | [배치 계산](scenarios/R4_LAYOUT.md)상 17대에 1,421㎡, 증설 자리 포함 1,668㎡다. 초기 개략도 1,400㎡와 구분한다. |

## 첫 회의에서 결정할 것

현재 포토 25장에 65분이면 시간당 약 23장이다. [실무 비교 1장](PRACTICE_REVIEW.md)에서 검토한 최신 설비와 차이가 크다. 같은 생산량이라도 처리 속도를 바꾸면 병목과 필요한 설비 수가 달라진다.

| 선택 | 적합한 목적 | 합의 후 작업 |
|---|---|---|
| A. 현재 축소 모델 유지 | 운영 정책 비교와 실시간 시연을 먼저 완성 | 모델 한계를 결과마다 표시한다. 다른 가정이 바뀐 경우 해당 분석만 다시 계산한다. |
| B. 시간당 웨이퍼 처리량(WPH)으로 재구성 | 설비 대수·투자비·면적의 현실성이 핵심 | 처리량 근거와 기준 부하를 갱신하고 모든 시나리오를 다시 실행한다. 이전 결과와 달라진 결론을 기록한다. |

**재개 제안**은 시연이 우선이면 A로 진행하는 것이다. 설비 투자·배치 규모를 핵심 성과로 제시하려면 B를 먼저 진행한다. 아직 팀이 확정한 선택은 없다.

1. [결정 기록 2장](DECISIONS.md) 13번에 A/B와 이유를 적고 1~12번의 부하·배치·품질·설비 크기·단가·지표 정의 등도 검토한다. 미결 항목에는 담당자와 검토일을 정한다.
2. [모델 근거 8장](FAB_MODEL.md)과 [입력값](../analysis/fab_params.yaml)을 대조한다. 변경 전후의 병목, 가동률, 증설 대수를 비교해 기록한다.
3. 다음 실험 담당자와 검토자를 정한다. 로트 보류를 구현하기 전에 로트 식별과 이력을 어디에 저장할지도 정한다. 현재 로트 경로는 시뮬레이션 로그와 SQL에서만 다루며 API 추가는 잠정 보류다.

## 다음 작업과 완료 기준

| 순서 | 작업 | 완료를 판단할 결과물 |
|---|---|---|
| 1 | R3-3 2부 · 증착·식각 PM 비교 | 웨이퍼 수·RF 사용 시간 기준 PM과 SPC 알람 기반 PM을 같은 조건에서 비교한다. 허용 기간과 정비 후 검증 시간을 포함하고 가동률·재공·PM 횟수·불량으로 권고안 하나를 낸다. |
| 1과 병행 가능 | R3-7 · 고장 시간 분해 | 포토 수리 시간 중 대기 비중을 계산해 예비 부품 확보나 원격 진단이 효과적일지 판단한다. |
| 2 | R3-4b·R3-6·R3-5 · 실시간 시연 | 설비 이벤트 → 알람 → 설비 정지·로트 보류 → 조치·검증 → 해제를 화면에서 재현한다. |
| 3 | R4-3·R4-4 · 배치와 증설 | 반송 거리의 사이클 타임 영향과 포토 증설 후 12개월 내 가동 가능성을 검토한다. |
| 4 | R4-5·R4-6과 포트폴리오 | 일일 생산 리포트, 로트 입출력 API 범위, 최종 시연·분석 자료를 정리한다. |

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
