# B04 · 로트·설비 이벤트 저장과 정지 기록 연결

모의실험이 만든 이벤트(투입, TrackIn/Out, 고장, 완료, 폐기 등)를 API로 받아 저장하고, 설비 정지를 기존 고장·PM 기록과 E10 상태 기록으로 바꾼다. **모두 합성 데이터이며 실제 공장 기록이 아니다.**

선행 문서: [B_HANDOFF1](B_HANDOFF1.md)(필드·중복 규칙), [A_HANDOFF1](A_HANDOFF1.md) 5장, [A03](A03_RECOVERY.md) 6장, [A07](A07_REPLAY.md)

## 1. 구조

```
POST /api/imports/lot-events ──(한 트랜잭션)──┬─ LotEvents           이벤트 원본
                                             ├─ MaintenanceRecords  Down+Up 한 쌍 = 고장·PM 1건
                                             └─ EquipmentStateEvents E10 상태
POST …/failures/{failureId}/phases ───────────── FailurePhases        고장 하위 구간
```

- `LotEvents`: 합의한 9개 값과 `Source`(항상 `Simulation`), `MaintenanceRecordId`. `(RunId, EventId)`는 고유 인덱스다. `EquipmentDown`인데 `MaintenanceRecordId`가 비어 있으면 **진행 중인 정지**다.
- `Id`는 받은 순서다. 같은 시각의 이벤트도 받은 순서로 읽는다.
- `FailurePhases`: 구간 이름, 시작·끝, `Assumed`(가정값 표시).
- 마이그레이션 `AddLotEvents`는 표 두 개를 더하기만 한다.

| 메서드·경로 | 동작 | 권한 |
|---|---|---|
| `POST /api/imports/lot-events` | `{ "records": [...] }` 최대 5,000건. 응답 `stored`, `duplicates` | 시스템 관리자 |
| `GET /api/lot-events` | 조회. `runId`, `lotId`, `equipmentCode`, `page`, `pageSize` | 네 가지 업무 역할 |
| `POST /api/equipment/{id}/failures/{failureId}/phases` | 고장 하위 구간 전체를 한 번에 저장 | 시스템 관리자, 정비 담당자 |
| `GET /api/equipment/{id}/failures/{failureId}/phases` | 하위 구간 조회. `assumed` 포함 | 네 가지 업무 역할 |

필드 이름은 다른 API처럼 `runId`, `eventId`, `occurredAt`, `equipmentCode`, `eventType`, `lotId`, `recipeId`, `maintenanceKind`, `cause`다. 빈 글자는 빈 값으로 본다.

## 2. 규칙

합의 문서와 다르거나 새로 정한 것만 근거를 적었다.

| 규칙 | 근거 |
|---|---|
| 필드, 빈 값, 오프셋 없는 시각 거부, 9개 값 비교, 전부 저장 또는 전부 거부(400, 0부터 센 `index`) | 합의 |
| `LotScrapped` 추가. 빈 값 규칙은 `LotCompleted`와 같다 | **총괄 결정, 사용자 확인 전** |
| Down과 Up은 다른 요청으로 와도 된다. Up이 오면 고장·PM 1건을 만든다. 짝 없는 Up과 이미 멈춘 설비의 Down은 거부 | **총괄 결정, 사용자 확인 전** (합의 문서는 "Up 없는 Down 거부") |
| 같은 실행의 같은 설비·같은 로트에서 저장된 가장 늦은 이벤트보다 이르면 거부. 같은 시각은 허용. 이미 저장된 이벤트의 재전송은 언제나 중복으로 성공 | **총괄 결정, 사용자 확인 전** |
| 짝 없는 `TrackOut`, 같은 설비에 이미 들어간 로트의 `TrackIn` 거부 | **B04에서 추가, 사용자 확인 전.** 받아 주면 "가공 중인 로트"가 틀려 Up 뒤 상태가 조용히 틀린다 |
| 길이가 0인 정지(Up 시각 = Down 시각) 거부 | 기존 고장·PM 기록의 규칙(끝 > 시작) |
| 진행 중인 정지와 겹치는 고장·PM은 기존 기록 API에서도 거부 | **B04에서 추가, 사용자 확인 전.** 받아 주면 나중에 올 Up이 겹침으로 막혀 재생을 이어 갈 수 없다 |

- 이벤트를 하나씩 순서대로 처리하므로 한 건씩 보내든 묶어 보내든 결과가 같다.
- 고장·PM 기록과 겹치거나, 같은 설비·같은 시각에 다른 출처의 상태가 있으면 전체 거부한다. 겹침 검사와 설비 잠금은 기존 것을 쓴다.
- `LotHold`, `HoldReleased`, `Alarm`은 저장만 한다. 보류 조건과 권한은 [B05](B05_LOT_HOLD.md)에 있다. 보류 중이거나 폐기로 결정된 로트의 `TrackIn`, `LotCompleted`는 거부한다.
- 출하 이벤트는 없다. `LotCompleted`는 완료이지 출하가 아니다.

### E10 상태를 정하는 방법

| 이벤트 | 상태 |
|---|---|
| `TrackIn` | 멈춰 있지 않으면 `Productive` |
| `TrackOut` | 멈춰 있지 않고 남은 로트가 없으면 `Standby` |
| `EquipmentDown` | 고장이면 `UnscheduledDowntime`, PM이면 `ScheduledDowntime` |
| `EquipmentUp` | 가공 중인 로트가 있으면 `Productive`, 없으면 `Standby` |

이유:

1. 상태 요약 API는 한 상태를 **다음 기록 시각까지** 잇는다. 그래서 정지 중에 상태를 하나라도 끼워 넣으면 정지시간이 잘린다. 재생 자료에는 Up과 같은 초의 `TrackIn`이 Up보다 먼저 오는 경우가 있다(14일에 48건). 정지 중의 TrackIn/Out은 상태를 바꾸지 않고, Up이 올 때 정한다.
2. 상태 기록은 같은 설비·같은 시각에 하나만 저장된다. TrackOut 직후 TrackIn처럼 같은 초에 여러 번 바뀌면 **마지막 상태**만 남긴다. `load_run.py`가 길이 0인 상태를 버리는 것과 같은 결과다.

### 고장 하위 구간 (A03)

- 구간은 `waiting → diagnosis → part_wait → repair → verification` 순서로 한 번씩만 온다. 없는 구간은 보내지 않는다.
- 첫 시작 = 고장 시작, 앞 구간의 끝 = 다음 구간의 시작, 마지막 끝 = 고장 끝이어야 한다. **허용 오차는 0초다.** A03은 초 단위로 자른 경계 하나를 앞뒤 구간이 함께 쓰므로 어긋날 이유가 없고, 이어지기만 하면 합은 고장 시간과 같다.
- `duration_h`는 자르기 전 값이라 시각 차이와 1초까지 다를 수 있다. API는 받지 않고 시각에서 다시 계산한다.
- `assumed`는 구간마다 필수이며 빠지면 거부한다. 구간 비율은 가정이므로 원인 분석의 근거로 쓰지 않는다.

## 3. 다시 실행하기

PowerShell, 저장소 루트. `-p factoryops-b04`는 평소 개발 DB와 **다른 DB**를 쓰게 하므로 빠뜨리지 않는다. 다른 API가 5080 포트를 쓰고 있으면 먼저 멈춘다.

```powershell
# 1) .NET 시험 (약 2분)
docker compose -p factoryops-b04 run --rm --build test

# 2) API와 DB 실행. API가 대답할 때까지 기다린다
docker compose -p factoryops-b04 up -d --build --wait api
do { Start-Sleep 2; try { $ok = Invoke-WebRequest http://127.0.0.1:5080/openapi/v1.json -UseBasicParsing } catch { $ok = $null } } until ($ok)

# 3) 파이썬 준비 (처음 한 번)
python -m venv ../venv-analysis
../venv-analysis/Scripts/pip install -r analysis/requirements.txt

# 4) .env의 값을 이 창에서만 쓰는 환경 변수로 옮긴다 (화면에 나오지 않는다)
Get-Content .env | Where-Object { $_ -match '^FACTORYOPS_\w+=' } | ForEach-Object { $k, $v = $_ -split '=', 2; Set-Item "env:$k" $v.Trim().Trim("'`"") }
$env:PYTHONUTF8 = '1'

# 5) 공동 인계 1의 44행을 두 번, A03 고장 5건과 하위 구간
../venv-analysis/Scripts/python analysis/experiments/b04_check.py handoff1
../venv-analysis/Scripts/python analysis/experiments/b04_check.py phases

# 6) 14일 재생: 4,001건에서 멈춤 → API 재시작 → 이어서 → 전체 재전송
../venv-analysis/Scripts/python analysis/experiments/a07_replay.py --api --batch 1000 --limit 4001
docker compose -p factoryops-b04 restart api
do { Start-Sleep 2; try { $ok = Invoke-WebRequest http://127.0.0.1:5080/openapi/v1.json -UseBasicParsing } catch { $ok = $null } } until ($ok)
../venv-analysis/Scripts/python analysis/experiments/a07_replay.py --api --batch 1000
../venv-analysis/Scripts/python analysis/experiments/a07_replay.py --api --batch 1000

# 7) API에서 읽어 기대값과 대조 (읽기만)
../venv-analysis/Scripts/python analysis/experiments/b04_check.py run

# 8) 파이썬 시험
../venv-analysis/Scripts/python -m pytest -q analysis/tests/test_a07_replay.py

# 9) 끝내기. DB 자료(볼륨)는 남는다
docker compose -p factoryops-b04 stop -t 60
```

`--batch`를 빼면 한 건씩 보낸다. 한 건에 약 0.05초라 14일 전체는 8분쯤 걸릴 것으로 계산된다(전체를 한 건씩 보내 재지는 않았다). 1,000건씩 묶었을 때는 9,612건을 보내는 데(새 저장 5,611건) 7초 걸렸다.

## 4. 확인 결과 (2026-12-31, 새 볼륨 `factoryops-b04`)

| 확인 | 기대 | 관측 |
|---|---:|---:|
| `handoff1/events.csv` 1회차 stored / duplicates | 43 / 1 | 43 / 1 |
| 2회차 stored / duplicates | 0 / 44 | 0 / 44 |
| DB에 있는 이벤트, 파일과 다른 것 | 43, 0 | 43, 0 |
| 14일 이벤트 | 9,612 | 9,612 |
| 재생기와 순서·9개 값이 다른 이벤트 | 0 | 0 |
| 투입 / 완료 / 폐기 / 기말 재공 | 309 / 279 / 6 / 24 | 309 / 279 / 6 / 24 |
| 고장 정지 (고장 기록 / E10 요약) | 214.85 h | 214.85 / 214.85 h |
| PM 정지 (PM 기록 / E10 요약) | 487.08 h | 487.08 / 487.08 h |
| 설비 17대의 고장·PM 횟수와 시간, 두 경로 (136개 값) | 차이 0 | 차이 0 |
| A03 고장 5건, 구간 21개 | 합 = 고장 시간, 모두 `assumed` | 같음 |

끊었다가 이어 보낸 순서와 결과:

| 순서 | stored | duplicates | DB |
|---|---:|---:|---:|
| 한 건씩 500건 | 500 | 0 | 500 |
| 한 건씩 보내는 도중 프로그램을 강제로 끔 | – | – | 714 |
| 4,001건까지 (진행 중인 정지 2건을 남기고 멈춤) | 3,287 | 714 | 4,001 |
| **API 재시작** 뒤 나머지 | 5,611 | 4,001 | 9,612 |
| 전체 재전송 | 0 | 9,612 | 9,612 |
| **API 재시작** 뒤 전체 재전송 | 0 | 9,612 | 9,612 |

E10의 생산 시간도 시뮬레이터의 상태 기록과 비교했다. 설비마다 0~1.2시간 적었다. 종료 시점에 가공 중인 로트는 이벤트로 내보내지 않기 때문이다. 첫 이벤트 전 시간은 상태를 몰라 요약의 `noDataHours`로 나온다(설비마다 2.2~9.1시간).

시험: .NET 148개 통과(이벤트 시험 12개 포함), Python 382개 통과·1개 건너뜀(원본 자료가 없는 시험).

**이번에 고친 문제:** API 클라이언트의 기본 주소가 `localhost`라 Windows에서 요청마다 약 2.1초 늦었다(IPv6를 먼저 시도한다). `127.0.0.1`로 바꾸니 0.03초가 됐다. 이 클라이언트를 쓰는 B03·적재 프로그램도 함께 빨라진다.

## 5. 한계

- 실제 설비와 연결하지 않았다. 14일 실행 하나(시드 1)로만 대조했다.
- 상태 기록은 설비·시각마다 하나이고 고장·PM은 실행이 달라도 겹칠 수 없다. **같은 기간의 다른 시나리오는 같은 DB에 함께 넣을 수 없다.** 비교하려면 DB를 나누거나 기간을 옮긴다.
- 이벤트 가져오기는 한 번에 요청 하나만 처리한다. 여러 실행을 동시에 많이 보내는 부하는 재지 않았다.
- 투입 두 번, 완료 뒤의 TrackIn처럼 로트 단계의 순서는 검사하지 않는다. B05에서 보류 규칙과 함께 정한다.
- 저장한 이벤트와 하위 구간을 고치거나 지우는 API는 없다.
- 재생기 설정이 바뀌면 이벤트 번호와 내용이 달라져 같은 실행 이름으로는 거부된다. 새 DB에서 다시 시작한다.
- Engineering 포함 여부에 따른 지표 차이(R3-7의 나머지)는 하지 않았다.
