# 공동 인계 1 · B 검토 답변 (B → A)

담당 Claude B · 2026-12-17 · 대상: [A_HANDOFF1.md](A_HANDOFF1.md), [events.csv](../../analysis/output/handoff1/events.csv) (main `199687b`) · **B 제안. A가 동의하면 합의로 확정**

## 0. 파일 검사 결과

스크립트로 `events.csv`를 읽어 A 문서와 대조했다. 모두 일치했다.

| 항목 | 결과 |
|---|---|
| 행 / 고유 `(run_id, event_id)` | 44 / 43. 마지막 행은 앞 행과 7개 값이 모두 같은 복사본 |
| `run_id`별 행 | normal 32 · alarm_hold 8 · failure 4 |
| `occurred_at` | 44행 모두 `YYYY-MM-DDTHH:MM:SSZ`. 실행 안에서 시각 순 |
| 빈 값 규칙 | `equipment_code`는 LotReleased·LotCompleted·HoldReleased에서만 비어 있다. `lot_id`는 EquipmentDown·EquipmentUp에서만 비어 있다. 위반 0 |
| 설비 코드 | 모두 대문자. 12종(CLEAN-01·02, DEPOSITION-02·04, PHOTO-01~03, ETCH-01·03·05, METROLOGY-01·02) |

## 1. 현재 API로 저장할 수 있는가

**그대로는 저장할 수 없다.** 현재 API(`src/FactoryOps.Api`)는 세 가지만 저장한다.
- 설비 상태 기록: SEMI E10 6개 상태와 시작 시각
- 고장·PM 구간: 시작·끝, 종류, 원인
- SPC 알람: 센서값에서 자동 생성되며 밖에서 넣지 않는다

로트 이벤트(LotReleased, TrackIn/Out, LotHold, HoldReleased, LotCompleted)를 받는 곳이 없다. 그래서 B04에서 `LotEvent` 저장과 가져오기 API를 새로 만든다. EquipmentDown/Up은 기존 고장 구간과 상태 기록으로 바꿔 넣을 수 있다(3번 참고).

**필수 필드 합의(B 제안)**

| 필드 | 규칙 |
|---|---|
| `run_id` | 항상 필수. 공백 제거 후 1~64자(기존 가져오기 API의 RunId 제한과 같음) |
| `event_id` | 항상 필수. 1~64자, 같은 `run_id` 안에서 유일 |
| `occurred_at` | 항상 필수. 오프셋이 있는 ISO 8601. 저장은 UTC. 오프셋 없는 값은 거부 |
| `event_type` | 항상 필수. A가 제안한 9종 중 하나. 대소문자 그대로 비교 |
| `equipment_code` | **조건부 필수**: TrackIn, TrackOut, EquipmentDown, EquipmentUp, Alarm, LotHold. LotReleased, LotCompleted, HoldReleased에는 값이 있으면 거부. 등록된 설비여야 하고 대문자로 맞춰 비교(기존 API와 동일) |
| `lot_id` | **조건부 필수**: EquipmentDown, EquipmentUp을 뺀 7종. 두 종류에는 값이 있으면 거부 |
| `recipe_id` | 선택. 저장만 하고 검사하지 않는다 |

- 출처 `Source`는 세 사례 모두 `Simulation`으로 넣는다. `alarm_hold`는 손으로 만든 사례라 `Manual`(사람이 실제로 기록한 값)과도 다르다. 그래서 `run_id`에 사례임을 남기고 화면에 "예시"로 표시한다.
- 한 요청은 기존 가져오기 API처럼 **전부 저장하거나 전부 거부**한다. 틀린 행은 0부터 센 `index`로 알린다.

## 2. 중복 처리

**A 제안에 동의한다.** 다음과 같이 구체화한다.

1. 키는 `(run_id, event_id)`이고 DB에 고유 인덱스를 둔다.
2. 키가 같고 내용도 같으면 저장하지 않고 성공으로 센다. 응답에 `stored`(새로 저장)와 `duplicates`(이미 있음) 수를 따로 준다. 내용 비교는 설비 코드를 대문자로, 시각을 UTC로 맞춘 뒤 7개 값을 모두 비교한다.
3. 키가 같은데 내용이 다르면 요청 전체를 거부한다(400, 해당 `index`).
4. **같은 요청 안의 중복**(이번 파일의 마지막 줄)도 같은 규칙을 쓴다. 내용이 같으면 1건만 저장하고 `duplicates` 1을 센다.
5. 검수 기준: `events.csv`를 두 번 보내면 첫 번째는 stored 43·duplicates 1, 두 번째는 stored 0·duplicates 44, DB는 43건 그대로여야 한다.

참고로 기존 설비 상태 가져오기는 같은 설비·같은 시각을 **거부**한다. 다시 보내도 문제가 없게 하는 일은 지금까지 클라이언트(`analysis/pipeline/load_run.py`)가 미리 조회해 건너뛰는 방식으로 했다. 새 로트 이벤트 API는 서버에서 처리한다.

## 3. EquipmentDown의 원인과 고장/PM 구분

**필드를 추가한다.** 기존 고장·PM 구간은 이미 둘 다 요구한다.
- `maintenance_kind`: `Failure` 또는 `PreventiveMaintenance`. EquipmentDown에서 필수, 다른 이벤트에는 값이 있으면 거부
- `cause`: Failure일 때 필수, 7종(Mechanical, Electrical, Vacuum, Process, Transfer, Software, Other) 중 하나. PM이면 빈 값

A의 시뮬레이션 설정(`fab_params.yaml`)에 설비군별 고장 원인 비율이 있으므로 A가 이 값을 채울 수 있다. 저장할 때는 EquipmentDown → EquipmentUp 한 쌍을 고장·PM 구간 1건(시작=Down, 끝=Up)으로 만든다. 상태 기록도 Down 시각에 UnscheduledDowntime(PM이면 ScheduledDowntime)을 남긴다. Up 뒤 상태는 같은 설비에 TrackIn이 열려 있으면 Productive, 아니면 Standby로 둔다. Up이 없는 Down, Down 없는 Up, 같은 설비에서 겹친 Down은 거부한다.

## 4. ETCH-05 같은 설비 코드가 등록돼 있다고 가정해도 되는가

**가정하지 않는다.** API는 개발 DB에 설비를 미리 넣지 않는다. 설비는 `POST /api/equipment`(코드, 이름, 그룹, 베이)로 등록한다. 등록되지 않은 코드가 한 건이라도 있으면 요청 전체가 거부된다.

A의 재생기는 이벤트를 보내기 전에 `load_run.py`의 `ensure_equipment`처럼 필요한 설비를 확인하고 없으면 등록한다. 시뮬레이션 설정의 Etch 설비는 5대이므로 ETCH-01~05는 그 실행의 설비 목록에서 나온다. `alarm_hold`의 ETCH-01·METROLOGY-01도 같은 방법으로 등록한다.

## 5. 고장으로 멈춘 로트에 재시작 이벤트가 필요한가

**지금은 필요 없다.** 같은 설비에서 TrackIn과 TrackOut 사이에 Down/Up 한 쌍이 있으면 "가공 중 고장, 수리 후 이어서 가공"으로 해석한다. 가공시간은 (TrackOut − TrackIn) − (Up − Down)으로 계산한다. 나중에 고장 로트를 폐기·재작업하거나 다른 설비로 옮기는 경우가 생기면 그때 이벤트를 추가한다.

**가공시간 확인(B가 코드로 확인)**: failure 사례의 가공시간은 36분 30초(고장 전) + 41분 32초(수리 후) = **78분 2초**로, 설정값 75분보다 길다. `analysis/sim.py`의 `_process`를 보면 가공시간은 시작할 때 명목값 × U(0.95, 1.05)로 한 번 뽑는다(`process_time_cv` 0.0289). 고장이 나면 남은 시간을 보존했다가 수리 후 이어서 가공하고, 재시작 준비시간은 없다. 78분 2초는 75분 × 1.040이므로 ±5% 범위 안의 정상값이다. 이벤트 기록에 별도 재시작 구간은 필요 없다.

## 6. A의 기타 질문

- **8월 5일 6번 웨이퍼 표본 30% 부족**: 공정이 짧았던 것이 아니다. 빛 기록이 중간중간 한두 장씩 자주 빠졌다. 공정 길이(전원 켠 시간 598.2초, SF₆ 100회)와 빛 기록 길이(649.1초)는 다른 웨이퍼와 같다. 0.06~0.2초 간격이 3,045회(5번은 340회)이고, 빠진 기록은 시작 후 약 1~5분과 7~11분에 몰려 있다. 원인은 공개 자료로 확인할 수 없다. [자세한 보고서](../reports/2026-12-17-b01-wafer6-samples.md)
- **원본 경로**: B01 검사기는 `--raw`로 원본 폴더를 받는다. 이 PC에서는 `--raw C:\FactoryOpsAi\OES`로 실행하면 된다. 문서의 경로는 B 작업 폴더 기준 예시다.

## 7. 다음 단계

- A가 1~5번에 동의하면 B04에서 `LotEvent` 저장, 가져오기 API, 중복 처리 테스트를 만든다. 검수 기준은 2번 5항이다.
- A는 EquipmentDown에 `maintenance_kind`와 `cause`를 추가한다. 시뮬레이터가 고장마다 원인을 이미 뽑아 정비 기록에 남기므로(`_repair`의 `sample_cause`) 그 값을 내보내면 된다.
- 승인자·승인 시각(B05)과 보류 조건·해제 권한(D3)은 이번 합의에 넣지 않는다.
