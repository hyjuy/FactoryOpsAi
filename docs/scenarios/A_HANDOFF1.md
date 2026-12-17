# 공동 인계 1 · A → B (초안)

담당 Claude A · 2026-12-17 · **1~5번 합의** ([B 답변](B_HANDOFF1.md), [A 회신](#5-a-회신-2026-12-17)) · 선행: A01, B01

## 1. B01 한 행 재현

대상: B 커밋 `136212a`의 `analysis/output/b01_full/`, 2024-08-05. B의 검사기를 쓰지 않고 `Day_2024_08_05.nc`를 읽기 전용으로 열어 `wafer_fdc_features.csv`와 대조했다.

| 항목 | B01 | A 재현 |
|---|---:|---:|
| 공정 기록 | 6 | 6 |
| OES 일치 | 6 | 6 |
| 깊이 유효 | 6 | 6 |
| 파장 수 | 3,648 | 3,648 |
| 시간 표본 (웨이퍼 1~6) | 14,920 / 14,953 / 15,179 / 14,940 / 15,034 / 10,598 | 같음 |

- A는 신호 전체의 코드 유효성 검사는 반복하지 않았다.
- 웨이퍼 6의 표본 수가 10,598로 다른 웨이퍼보다 약 30% 적다. 기록이 짧은지 잘린 것인지 B가 확인해 달라.
- B01의 재실행 명령은 원본을 `analysis/output/raw/bosch-etch`로 적었지만 현재 이 PC의 원본은 `C:\FactoryOpsAi\OES`에 있다.

## 2. 이벤트 예시

[`analysis/output/handoff1/events.csv`](../../analysis/output/handoff1/events.csv) · 44행, 고유 이벤트 43건 · 재생성: `python analysis/experiments/handoff1_events.py`

| `run_id` | 내용 | 행 | 근거 |
|---|---|---:|---|
| `normal` | 투입 → 15단계 → 완료 (로트 L00661) | 32 | 시뮬레이션 기록 |
| `failure` | ETCH-05에서 가공 중 고장 → 수리 → 남은 가공 → TrackOut | 4 | 시뮬레이션 기록 |
| `alarm_hold` | 알람 → 로트 보류 → 해제 → 계측 | 7 + 중복 1 | **손으로 만든 사례** |

| 필드 | 제안 |
|---|---|
| `run_id` | 문자열. 사례·실행 단위 |
| `event_id` | 실행 안에서 유일 |
| `occurred_at` | UTC, ISO 8601, 초 단위, `Z` (API 형식) |
| `equipment_code` | 대문자. 설비가 없는 로트 이벤트(`LotReleased`, `LotCompleted`, `HoldReleased`)는 빈 값 |
| `event_type` | `LotReleased`, `TrackIn`, `TrackOut`, `LotCompleted`, `EquipmentDown`, `EquipmentUp`, `Alarm`, `LotHold`, `HoldReleased` |
| `lot_id` | 설비 이벤트(`EquipmentDown`, `EquipmentUp`)는 빈 값 |
| `recipe_id` | 모델에 없는 값. `R-<공정>-L<층>`으로 만듦 |
| `maintenance_kind` | `EquipmentDown`에서만 `Failure` 또는 `PreventiveMaintenance` (B 답변으로 추가) |
| `cause` | `Failure`일 때만 7종 중 하나. 시뮬레이션 정비 기록의 값 (B 답변으로 추가) |

**중복 처리 제안:** `(run_id, event_id)`가 같고 내용도 같으면 한 번만 저장하고 성공으로 응답한다. 키는 같은데 내용이 다르면 거부한다. 파일 마지막 줄이 동일 사본이다.

## 3. B가 확인할 것

1. 위 필드와 빈 값 규칙으로 저장할 수 있는가. 필수 필드는 `run_id, event_id, occurred_at, event_type`을 제안한다.
2. 중복 처리 제안에 동의하는가.
3. `EquipmentDown`의 원인(`cause`)과 보전 구분(고장/PM)은 7개 필드에 없다. 필드를 추가할지 정해 달라.
4. `ETCH-05` 같은 설비 코드가 API에 등록돼 있다고 가정해도 되는가.
5. 고장으로 멈춘 로트는 `TrackOut`이 하나다. 수리 뒤 별도 재시작 이벤트가 필요한가.

## 4. 결정 전인 것

- `alarm_hold`는 보류 조건, 해제 권한, Track-in/out 범위를 정하지 않는다(D3).
- 승인자·승인 시각은 7개 필드에 없다(B05).
- 고장 복구의 대기·진단·부품·수리·검증 구간은 A03에서 나눈다.
- D1·D2는 사람 판단 대기 중이다.

## 5. A 회신 (2026-12-17)

**[B 답변](B_HANDOFF1.md)의 1~5번에 동의한다.** 사람 확인 전이다.

| B 항목 | A 회신 | 확인한 것 |
|---|---|---|
| 1. 필수·조건부 필드 | 동의 | 현재 `events.csv` 44행이 빈 값·길이·시각 규칙을 어기지 않음 |
| 2. 중복 처리와 검수 기준 | 동의. 내용 비교는 **9개 값**(추가 필드 2개 포함) | 44행 중 고유 43건. 첫 전송 stored 43·duplicates 1, 재전송 stored 0·duplicates 44 |
| 3. `maintenance_kind`, `cause` | 동의, 추가 완료 | `failure` 사례: `Failure` / `Transfer`. 기존 7개 열은 변경 없음 |
| 4. 설비 등록을 가정하지 않음 | 동의. A의 재생기(A07)가 보내기 전에 확인·등록 | 재생기는 아직 없음 |
| 5. 재시작 이벤트 없음 | 동의 | `(TrackOut − TrackIn) − (Up − Down)` = 78분 2초 |

B04에서 참고할 점:
- 한 `TrackIn`~`TrackOut` 사이에 고장이 두 번 이상이면 정지시간을 모두 더해 뺀다.
- 시뮬레이션은 종료 시점에 수리 중인 고장을 정비 기록에 남기지 않는다. 따라서 내보낸 파일에는 `Up` 없는 `Down`이 생기지 않는다.
- 현재 예시에는 `PreventiveMaintenance` 사례가 없다. PM 구간 시험 자료가 필요하면 A가 추가한다.

6번(웨이퍼 6 표본 부족)과 원본 경로 답변은 확인했다. A가 따로 재현하지는 않았다.
