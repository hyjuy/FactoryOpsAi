# FactoryOps AI

실제 식각 장비 데이터로 이상을 찾고 식각 깊이를 예측해, 어떤 웨이퍼를 직접 재야 하는지 알려 주는 프로젝트입니다. 목표와 로드맵은 [계획서](docs/PLAN.md)에 있습니다.

| 데이터 | 쓰는 곳 |
|---|---|
| **공개 실측** ([Zenodo 17122442](https://doi.org/10.5281/zenodo.17122442), CC BY 4.0): 2024년 7~8월 식각 웨이퍼 96장, 깊이 유효 88장 | [이상 감지](docs/scenarios/R3_FDC_SPC.md), [시간 정렬](docs/scenarios/B02_OES_ALIGNMENT.md), [깊이 예측](docs/scenarios/B06_DEPTH_MODEL.md), [재측정 안내 화면](docs/scenarios/B03_WAFER_RESULTS.md) |
| **합성** (SMT2020을 참고한 축소 모의실험) | 병목, 납기, 정비, 증설 비교. 실제 공장의 실적이 아닙니다 |

BOSCH는 식각 방식의 이름이며 보쉬 회사의 공장 데이터라는 뜻이 아닙니다.

현재 API는 설비 정보 등록·수정·조회, 설비 상태(SEMI E10) 기록과 상태별 시간·가용률·가동률 요약, 고장·PM 기록과 MTBF·MTTR 계산, 센서값 수집과 SPC 규칙(WE1~WE4) 알람, 시뮬레이션 결과 대량 가져오기, 사용자 계정 관리를 제공합니다. 설비는 반도체 설비 그룹과 베이 정보를 가집니다.

## Windows에서 실행

Docker Desktop을 Linux 컨테이너 모드로 실행합니다. API와 .NET SDK는 컨테이너에서 실행할 수 있습니다.

1. 프로젝트 루트에 `.env` 파일을 만들고 아래 세 값을 로컬 개발용 값으로 설정합니다. SQL Server와 관리자에는 서로 다른 비밀번호를 사용합니다. 각각 8자 이상이며 대문자, 소문자, 숫자, 기호를 포함하면 두 서비스의 기본 비밀번호 조건을 충족합니다.

   ```dotenv
   FACTORYOPS_SQL_PASSWORD='<SQL Server 비밀번호>'
   FACTORYOPS_ADMIN_USERNAME='factory-admin'
   FACTORYOPS_ADMIN_PASSWORD='<API 관리자 비밀번호>'
   ```

2. 프로젝트 루트에서 API와 DB를 시작합니다.

   ```powershell
   docker compose up -d --build
   docker compose logs api
   ```

3. [OpenAPI 명세](http://localhost:5080/openapi/v1.json)에서 경로와 입력 모델을 확인합니다.

Docker는 SQL Server가 쿼리에 응답한 후 API를 시작합니다. API가 처음 실행되면 `FactoryOps` 개발 DB와 초기 관리자 계정을 생성합니다. DB는 Docker 볼륨에 저장됩니다. `.env`의 관리자 비밀번호를 수정해도 이미 만들어진 계정의 비밀번호는 자동으로 바뀌지 않습니다.

### 로그인하고 첫 설비 등록하기

`Get-Credential` 창에는 `.env`에 설정한 API 관리자 계정과 비밀번호를 입력합니다.

```powershell
$api = 'http://localhost:5080'
$admin = Get-Credential -UserName 'factory-admin' -Message 'FactoryOps API 관리자 로그인'
$loginBody = @{
    userName = $admin.UserName
    password = $admin.GetNetworkCredential().Password
} | ConvertTo-Json
$session = Invoke-RestMethod "$api/api/auth/login" -Method Post -ContentType 'application/json; charset=utf-8' -Body $loginBody
$headers = @{ Authorization = "Bearer $($session.accessToken)" }

$equipment = Invoke-RestMethod "$api/api/equipment" -Method Post -Headers $headers `
    -ContentType 'application/json; charset=utf-8' -Body (@{ code = 'photo-001'; name = '노광기 1호기'; type = 'Photo'; bay = 'photo-01' } | ConvertTo-Json)
Invoke-RestMethod "$api/api/equipment/$($equipment.id)" -Headers $headers

# 수정할 때는 조회로 받은 rowVersion을 함께 보냅니다.
$current = Invoke-RestMethod "$api/api/equipment/$($equipment.id)" -Headers $headers
Invoke-RestMethod "$api/api/equipment/$($equipment.id)" -Method Put -Headers $headers `
    -ContentType 'application/json; charset=utf-8' `
    -Body (@{ code = $current.code; name = '노광기 1호기(EUV)'; type = $current.type; bay = $current.bay; rowVersion = $current.rowVersion } | ConvertTo-Json)
```

| 메서드·경로 | 동작 | 접근 권한 |
|---|---|---|
| `POST /api/auth/login` | 로그인 후 액세스 토큰 발급 | 공개 |
| `GET /api/equipment` | 코드 순으로 설비 목록 조회 | 네 가지 업무 역할 |
| `GET /api/equipment/{id}` | 설비 한 대 조회 | 네 가지 업무 역할 |
| `POST /api/equipment` | 설비 등록 | 시스템 관리자 |
| `PUT /api/equipment/{id}` | 설비 코드·이름·그룹·베이 수정 (조회로 받은 `rowVersion` 필요) | 시스템 관리자 |
| `GET /api/equipment/{id}/states` | 설비 상태 기록 조회 (`from`, `to`로 기간 지정) | 네 가지 업무 역할 |
| `POST /api/equipment/{id}/states` | 설비 상태 변경 기록 | 시스템 관리자, 현장 작업자, 정비 담당자 |
| `GET /api/equipment/state-summary` | 설비별 E10 상태 시간·가용률·가동률 (`from`, `to` 필수, `type`, `runId` 선택) | 네 가지 업무 역할 |
| `GET /api/equipment/{id}/failures` | 고장 기록 조회 (`from`, `to`로 기간 지정) | 네 가지 업무 역할 |
| `POST /api/equipment/{id}/failures` | 고장 기록 (원인 분류, 시작·종료 시각) | 시스템 관리자, 정비 담당자 |
| `GET /api/equipment/{id}/preventive-maintenance` | PM 기록 조회 (`from`, `to`로 기간 지정) | 네 가지 업무 역할 |
| `POST /api/equipment/{id}/preventive-maintenance` | PM 기록 (시작·종료 시각) | 시스템 관리자, 정비 담당자 |
| `GET /api/equipment/{id}/reliability` | 설비 한 대의 기간별 MTBF·MTTR (`from`, `to` 필수) | 네 가지 업무 역할 |
| `GET /api/equipment/reliability` | 설비 그룹의 기간별 MTBF·MTTR (`type`, `from`, `to` 필수) | 네 가지 업무 역할 |
| `POST /api/imports/equipment-states` | 설비 상태 기록 대량 가져오기 (최대 5,000건) | 시스템 관리자 |
| `POST /api/imports/maintenance-records` | 고장·PM 기록 대량 가져오기 (최대 5,000건) | 시스템 관리자 |
| `POST /api/imports/sensor-readings` | 센서값 대량 수집과 SPC 판정 (최대 5,000건) | 시스템 관리자 |
| `GET /api/equipment/{id}/sensor-readings` | 센서값 조회 (페이지 나눔) | 네 가지 업무 역할 |
| `GET /api/spc/limits`, `PUT /api/spc/limits/{equipmentCode}/{parameter}` | SPC 관리 한계 조회·설정 | 조회: 네 가지 업무 역할, 설정: 시스템 관리자, 정비 담당자 |
| `GET /api/alarms`, `POST /api/alarms/{id}/acknowledge`, `POST /api/alarms/{id}/close` | SPC 알람 조회·확인·닫기 | [센서값과 SPC 알람](#센서값과-spc-알람) 참고 |
| `POST /api/imports/wafer-results` | 웨이퍼 실측·예측값 저장 (최대 5,000건, [설명](docs/scenarios/B03_WAFER_RESULTS.md)) | 시스템 관리자 |
| `GET /api/equipment/{id}/wafer-results`, `GET /api/equipment/{id}/depth-review` | 웨이퍼 값 조회, 재야 할 웨이퍼 판단 (화면 `/wafers.html`) | 네 가지 업무 역할 |
| `POST /api/imports/lot-events` | 로트·설비 이벤트 저장, 정지를 고장·PM·상태 기록으로 변환 (최대 5,000건, [설명](docs/scenarios/B04_EVENTS.md)) | 시스템 관리자 |
| `GET /api/lot-events` | 로트·설비 이벤트 조회 (`runId`, `lotId`, `equipmentCode`, `page`, `pageSize`) | 네 가지 업무 역할 |
| `GET /api/equipment/{id}/failures/{failureId}/phases`, `POST` 같은 경로 | 고장 하위 구간 조회·저장 (가정값 표시 포함) | 조회: 네 가지 업무 역할, 저장: 시스템 관리자, 정비 담당자 |
| `GET /api/product-limits`, `PUT /api/product-limits/{parameter}` | 제품 측정 항목의 관리 한계·규격 조회·설정 | 조회: 네 가지 업무 역할, 설정: 시스템 관리자, 정비 담당자 |
| `POST /api/lot-measurements`, `GET /api/lot-holds`, `POST /api/lot-holds/{id}/remeasure`, `/record`, `/decide` | 제품 측정값 판정과 로트 보류·재측정·원인 기록·승인 ([설명](docs/scenarios/B05_LOT_HOLD.md), 화면 [`/monitor.html`](docs/scenarios/B07_MONITOR.md)) | 원인 기록은 정비 담당자만, 승인은 생산 관리자만. 나머지는 설명 참고 |
| `POST /api/users` | 사용자 계정 생성과 역할 1개 지정 | 시스템 관리자 |
| `GET /api/users/{id}` | 사용자 이름과 역할 조회 | 시스템 관리자 |

### 설비 그룹과 베이

설비의 `type`은 다음 다섯 그룹 중 하나입니다. 값은 대소문자를 구분합니다.

| `type` | 그룹 | 예시 설비 |
|---|---|---|
| `Clean` | 세정 | 습식 세정 장비 |
| `Deposition` | 증착 | CVD |
| `Photo` | 포토 | 노광기와 트랙 |
| `Etch` | 식각 | 건식 식각 장비 |
| `Metrology` | 계측 | 두께·선폭 측정 |

`bay`는 설비가 놓인 베이 코드입니다(필수, 20자 이하, 영문·숫자·`-`·`_`). 설비 코드처럼 대문자로 바꿔 저장하므로 `photo-01`은 `PHOTO-01`이 됩니다. 베이는 별도 목록 없이 코드 문자열로만 관리합니다.

### 설비 상태 기록 (SEMI E10)

설비 상태 변경은 "이 시각부터 이 상태가 되었다"는 기록 한 건으로 저장합니다. 한 상태는 같은 설비의 다음 기록 시각까지 이어집니다. `state`는 SEMI E10의 여섯 가지 기본 상태 중 하나이며 대소문자를 구분합니다.

| `state` | 의미 |
|---|---|
| `Productive` | 생산 중 (제품 웨이퍼 가공) |
| `Standby` | 생산 가능하지만 대기 중 (로트·작업자 없음 등) |
| `Engineering` | 공정·설비 개발이나 엔지니어링 실험 |
| `ScheduledDowntime` | 계획된 정지 (PM, 소모품 교체 등) |
| `UnscheduledDowntime` | 계획되지 않은 정지 (고장, 알람 등) |
| `NonScheduled` | 가동 계획이 없는 시간 (휴무, 미설치 등) |

```powershell
$states = "$api/api/equipment/$($equipment.id)/states"
Invoke-RestMethod $states -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' `
    -Body (@{ state = 'UnscheduledDowntime'; startedAt = '2026-12-01T10:00:00+09:00'; note = '진공 알람' } | ConvertTo-Json)
Invoke-RestMethod "${states}?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z" -Headers $headers
```

- `startedAt`은 시간대 오프셋을 포함한 ISO 8601 시각입니다(`Z` 또는 `+09:00`). 서버는 UTC로 바꿔 저장하고 응답도 UTC로 반환합니다.
- 조회의 `from`, `to`는 선택이며, `from` 이상 `to` 미만의 기록을 시각 순으로 반환합니다. 쿼리 문자열의 `+`는 공백으로 해석되므로 `Z`(UTC) 형식을 사용합니다. `from`이 `to`보다 늦거나 같으면 `400`입니다. 범위 시작 시점의 상태는 `from` 직전 기록이므로, 상태별 시간을 계산할 때는 범위를 조금 앞에서 시작해 조회합니다.
- 기록 순서는 시각 순이 아니어도 됩니다. 시뮬레이션 결과처럼 과거 기록을 나중에 넣을 수 있습니다. 같은 설비에 같은 시각(UTC 기준) 기록이 이미 있으면 `409`입니다.
- 미래 시각도 막지 않습니다(합성 데이터의 시뮬레이션 시각을 그대로 쓰기 위해서).
- 응답의 `recordedBy`는 기록한 사용자 이름입니다. 기록은 수정·삭제할 수 없습니다.

상태 기록 권한은 설비를 직접 다루는 현장 작업자·정비 담당자와 시스템 관리자에게 주고, 생산관리자는 조회만 합니다.

### E10 상태 요약 (가용률·가동률)

`state-summary`는 상태 기록으로 기간 [`from`, `to`)의 설비별 상태 시간과 가용률·가동률을 계산합니다.

```powershell
Invoke-RestMethod "$api/api/equipment/state-summary?type=Photo&from=2026-01-01T00:00:00Z&to=2026-02-01T00:00:00Z&runId=baseline-seed1" -Headers $headers
```

- `from`, `to`는 필수입니다. `type`(설비 그룹)을 생략하면 모든 설비를 코드 순으로 돌려줍니다.
- `runId`를 주면 그 묶음(대량 가져오기 때 지정한 이름)의 기록만 씁니다. 생략하면 `runId`가 없는 기록(한 건씩 기록한 값 등)만 씁니다. 여러 시뮬레이션 실행과 실제 기록이 섞여 같은 시간이 두 번 계산되지 않게 하기 위해서입니다.
- 한 상태는 같은 설비의 다음 기록 시각까지 이어지고, 마지막 상태는 `to`까지 이어진다고 봅니다. 기간 시작 시점의 상태는 `from` 직전 기록입니다. 기간 밖 부분은 잘라냅니다.
- `from` 전 기록이 없어 첫 기록 전까지 상태를 모르는 시간은 `noDataHours`로 따로 두고 아래 계산에서 뺍니다.

SEMI E10의 시간 분류를 따릅니다. 전체 시간(total time)은 여섯 상태로 나뉘고, 그중 가동 계획이 없는 비계획 시간(non-scheduled time)을 뺀 것이 운영 시간(operations time)입니다. 가동 가능 시간(uptime)은 생산·대기·엔지니어링, 정지 시간(downtime)은 계획·비계획 정지입니다.

| 응답 필드 | 정의 |
|---|---|
| `hoursByState` | 여섯 상태별 시간 (기록이 없는 상태도 0으로 포함) |
| `noDataHours` | (`to` − `from`) − 여섯 상태 시간의 합 |
| `operationsHours` | 여섯 상태 시간의 합 − `NonScheduled` (E10 operations time) |
| `uptimeHours` | `Productive` + `Standby` + `Engineering` (E10 uptime) |
| `availability` | `uptimeHours` ÷ `operationsHours` (E10 operational availability, 가용률) |
| `utilization` | `Productive` ÷ `operationsHours` (E10 operational utilization, 가동률) |

- `operationsHours`가 0이면 `availability`, `utilization`은 `null`입니다.
- 가동률의 분모를 전체 시간이 아니라 운영 시간으로 둔 것은, 휴무처럼 계획적으로 쓰지 않는 시간 때문에 설비 성능이 낮아 보이지 않게 하려는 E10의 operational 지표를 따른 것입니다. 전체 시간 기준(E10 total utilization)이 필요하면 `hoursByState.Productive ÷ (to − from)`으로 계산합니다.
- 이 값은 상태 기록만 씁니다. 고장·PM 기록으로 계산하는 MTBF·MTTR과는 서로 독립입니다.

### 고장·PM 기록

고장(`failures`)과 PM(예방 정비, `preventive-maintenance`)은 설비가 멈춘 구간 하나를 시작·종료 시각으로 기록합니다. 수리나 정비가 끝난 뒤 한 번에 기록하며, 진행 중인 정지는 아직 기록하지 않습니다.

```powershell
$failures = "$api/api/equipment/$($equipment.id)/failures"
Invoke-RestMethod $failures -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' `
    -Body (@{ cause = 'Vacuum'; startedAt = '2026-12-01T09:00:00+09:00'; endedAt = '2026-12-01T11:30:00+09:00'; note = '펌프 정지' } | ConvertTo-Json)
Invoke-RestMethod "$api/api/equipment/$($equipment.id)/preventive-maintenance" -Method Post -Headers $headers `
    -ContentType 'application/json; charset=utf-8' -Body (@{ startedAt = '2026-12-02T00:00:00Z'; endedAt = '2026-12-02T04:00:00Z' } | ConvertTo-Json)
Invoke-RestMethod "$api/api/equipment/$($equipment.id)/reliability?from=2026-12-01T00:00:00Z&to=2026-12-31T00:00:00Z" -Headers $headers
Invoke-RestMethod "$api/api/equipment/reliability?type=Photo&from=2026-12-01T00:00:00Z&to=2026-12-31T00:00:00Z" -Headers $headers
```

- 고장의 `cause`는 파레토 분석용 원인 분류로 다음 중 하나입니다(대소문자 구분): `Mechanical`(기계), `Electrical`(전기), `Vacuum`(진공), `Process`(공정 이상), `Transfer`(웨이퍼 반송·로봇), `Software`, `Other`. PM에는 원인이 없습니다.
- 시각은 상태 기록과 같이 오프셋 포함 ISO 8601이며 UTC로 저장·응답합니다. 응답의 `durationHours`는 `endedAt - startedAt`(시간)입니다.
- `endedAt`이 `startedAt`보다 늦지 않거나, 원인이 없거나 알 수 없으면 `400`입니다. 없는 설비는 `404`입니다.
- 같은 설비의 고장·PM 구간이 서로 겹치면 정지 시간이 두 번 계산되므로 `409`입니다. 끝 시각과 다음 시작 시각이 같은 것은 겹침이 아닙니다. 구간 겹침은 고유 인덱스로 막을 수 없으므로, 트랜잭션 안에서 설비별 잠금(`sp_getapplock`)을 잡은 뒤 검사하고 저장합니다. 같은 설비에 동시에 들어온 요청은 차례로 처리되어 하나만 저장되고 나머지는 `409`입니다. 잠금을 15초 안에 얻지 못하면 `503`이며 다시 시도합니다.
- 목록 조회의 `from`, `to`는 상태 기록과 같이 선택이며 시작 시각이 `from` 이상 `to` 미만인 기록을 반환합니다.
- 고장·PM 기록과 설비 상태 기록(`states`)은 서로 독립입니다. 고장을 기록해도 상태가 자동으로 `UnscheduledDowntime`이 되지 않습니다.

### MTBF·MTTR 계산

`reliability`는 기간 [`from`, `to`)의 고장·PM 기록으로 MTBF와 MTTR을 계산합니다. `from`, `to`는 필수이며, 설비 그룹용 경로에는 `type`(설비 그룹)도 필요합니다. 시간 단위는 모두 시간(hour)입니다.

| 응답 필드 | 정의 |
|---|---|
| `periodHours` | (`to` − `from`) × 대상 설비 대수 |
| `failureDowntimeHours` | 고장 구간 중 기간 안에 든 부분의 합 (기간 경계에서 자름) |
| `pmHours` | PM 구간 중 기간 안에 든 부분의 합 (기간 경계에서 자름) |
| `operatingHours` | `periodHours` − `failureDowntimeHours` − `pmHours` |
| `failureCount` | 시작 시각이 기간 안인 고장 건수 |
| `repairHours` | 그 고장들의 전체 수리 시간(`endedAt` − `startedAt`) 합. 기간을 넘겨 끝난 고장도 끝까지 셈 |
| `mtbfHours` | `operatingHours` ÷ `failureCount` |
| `mttrHours` | `repairHours` ÷ `failureCount` |
| `failuresByCause` | 원인별 고장 건수와 수리 시간, 건수 많은 순 (파레토용) |

- 고장이 0건이면 `mtbfHours`, `mttrHours`는 `null`입니다.
- 기간 전에 시작해 기간 안에서 끝난 고장은 건수에 넣지 않고, 기간 안의 정지 시간만 `failureDowntimeHours`에 반영합니다.
- 그룹 계산은 그 그룹의 모든 설비 값을 더한 뒤 나눕니다(설비별 MTBF의 평균이 아님). 그룹에 설비가 없으면 `equipmentCount`가 0이고 나머지는 0 또는 `null`입니다.
- 설비 설치일은 기록하지 않으므로, 기간 중간에 등록한 설비도 기간 전체를 가동 가능 시간으로 셉니다.
- 이 MTBF는 기간에서 고장·PM 시간을 뺀 시간 기준입니다. SEMI E10의 MTBFp(생산 시간 `Productive` 기준)와는 다릅니다. 상태 기록으로 계산하는 가용률·가동률은 `state-summary`에 있습니다.

고장·PM 기록 권한은 정비 담당자와 시스템 관리자에게 주고, 현장 작업자와 생산관리자는 조회와 MTBF·MTTR 계산만 합니다.

### 데이터 출처 (`source`, `runId`)

상태 기록과 고장·PM 기록에는 출처가 있습니다. 조회 응답에도 두 값이 들어 있습니다.

| 필드 | 의미 |
|---|---|
| `source` | `Manual`(사람이 API로 한 건씩 기록, 기본값) 또는 `Simulation`(시뮬레이션 결과를 가져온 합성 데이터) |
| `runId` | 대량 가져오기 때 지정한 묶음 이름 (예: 시뮬레이션 실행 이름). 없으면 `null` |

한 건씩 기록하는 API는 항상 `Manual`, `runId` 없음으로 저장합니다. 이 열을 추가하기 전에 있던 기록도 모두 `Manual`입니다. 분석할 때 실제 기록과 합성 데이터를 섞지 않도록 `source`와 `runId`로 구분합니다.

### 대량 가져오기

시뮬레이션의 `e10_state_log.csv`, `maintenance_log.csv`처럼 많은 기록을 한 번에 넣습니다. 시스템 관리자만 쓸 수 있습니다.

```powershell
$body = @{
    source = 'Simulation'
    runId = 'baseline-seed1'
    records = @(
        @{ equipmentCode = 'Photo-01'; state = 'Productive'; startedAt = '2026-01-01T00:00:00Z' },
        @{ equipmentCode = 'Photo-01'; state = 'Standby'; startedAt = '2026-01-01T00:42:00Z'; note = 'no lot' }
    )
} | ConvertTo-Json -Depth 3
Invoke-RestMethod "$api/api/imports/equipment-states" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $body

$body = @{
    source = 'Simulation'
    runId = 'baseline-seed1'
    records = @(
        @{ equipmentCode = 'Photo-01'; kind = 'Failure'; cause = 'Vacuum'; startedAt = '2026-01-02T03:00:00Z'; endedAt = '2026-01-02T05:30:00Z' },
        @{ equipmentCode = 'Photo-01'; kind = 'PreventiveMaintenance'; cause = ''; startedAt = '2026-01-07T00:00:00Z'; endedAt = '2026-01-07T04:00:00Z'; note = 'weekly' }
    )
} | ConvertTo-Json -Depth 3
Invoke-RestMethod "$api/api/imports/maintenance-records" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $body
```

- 본문은 `source`(`Manual` 또는 `Simulation`, 생략하면 `Manual`), `runId`(선택, 64자 이하), `records`(1~5,000건)입니다. 더 많은 기록은 5,000건씩 나눠 보냅니다.
- 상태 기록 한 건은 `equipmentCode`, `state`, `startedAt`, `note`(선택)이고, 고장·PM 기록 한 건은 `equipmentCode`, `kind`(`Failure` 또는 `PreventiveMaintenance`), `cause`, `startedAt`, `endedAt`, `note`(선택)입니다.
- `equipmentCode`는 등록된 설비 코드입니다. 대소문자를 구분하지 않으므로 시뮬레이션의 `tool_id`(`Photo-01`)를 그대로 쓸 수 있습니다. 설비는 미리 등록해 둡니다.
- 검사 규칙은 한 건씩 기록하는 API와 같습니다. E10 상태 이름, 고장 원인 분류(PM은 원인 없음, 빈 문자열은 없음으로 봄), `endedAt` > `startedAt`, 같은 설비·같은 시각 상태 중복, 같은 설비 고장·PM 구간 겹침을 검사합니다. 중복과 겹침은 DB의 기존 기록뿐 아니라 같은 요청 안의 기록끼리도 검사합니다.
- 요청 하나는 한 트랜잭션입니다. 한 건이라도 틀리면 아무것도 저장하지 않고 `400`을 반환합니다. 응답의 `index`는 틀린 기록의 위치(0부터)이고 `detail`에 이유가 있습니다. 같은 요청의 두 기록이 겹치면 요청에서 뒤에 있는 기록을 알립니다. 이미 가져온 기록을 다시 보내도 중복·겹침으로 `400`이 됩니다.
- 성공하면 `200`과 `{ "imported": n }`을 반환합니다.
- 요청 크기와 관계없이 DB 조회는 설비 코드 조회 1번, 기존 기록 조회 1번이고, 저장은 EF Core가 여러 행씩 묶어서 보냅니다.

### 센서값과 SPC 알람

설비는 로트를 하나 처리할 때마다 센서 항목별 요약값(평균) 1개를 남긴다고 봅니다(FDC summary). 이 값을 모아 SPC(통계적 공정 관리) 규칙으로 판정하고, 위반이 있으면 알람을 만듭니다. 시뮬레이션의 `sensor_log.csv`(`tool_id, group, lot_id, parameter, value, measured_at`)를 그대로 넣을 수 있게 만들었습니다.

| 메서드·경로 | 동작 | 접근 권한 |
|---|---|---|
| `POST /api/imports/sensor-readings` | 센서값 대량 수집 (최대 5,000건, 한 트랜잭션) 후 SPC 판정 | 시스템 관리자 |
| `GET /api/equipment/{id}/sensor-readings` | 센서값 조회 (`parameter`, `from`, `to`, `runId`, `page`, `pageSize`) | 네 가지 업무 역할 |
| `PUT /api/spc/limits/{equipmentCode}/{parameter}` | 관리 한계(`center`, `sigma`)와 적용 규칙 설정 | 시스템 관리자, 정비 담당자 |
| `GET /api/spc/limits` | 관리 한계 목록 (`equipmentCode` 선택) | 네 가지 업무 역할 |
| `GET /api/alarms` | 알람 목록 (`status`, `equipmentCode`, `from`, `to`, `runId`, `page`, `pageSize`) | 네 가지 업무 역할 |
| `POST /api/alarms/{id}/acknowledge` | 알람 확인 | 시스템 관리자, 현장 작업자, 정비 담당자 |
| `POST /api/alarms/{id}/close` | 조치 내용(`action`)을 적고 알람 닫기 | 시스템 관리자, 정비 담당자 |

센서 항목은 설비 그룹마다 정해져 있습니다(대소문자 구분). 다른 그룹 설비나 목록에 없는 항목은 `400`입니다.

| 그룹 | `parameter` | 단위 | 의미 |
|---|---|---|---|
| `Etch` | `ChamberPressure` | mTorr | 챔버 압력 |
| `Etch` | `RfPower` | W | RF 전력 |
| `Etch` | `EscTemperature` | °C | 정전척 온도 |
| `Deposition` | `ChamberPressure` | Torr | 챔버 압력 |
| `Deposition` | `HeaterTemperature` | °C | 히터 온도 |
| `Deposition` | `GasFlow` | sccm | 가스 유량 |

```powershell
Invoke-RestMethod "$api/api/spc/limits/Etch-01/RfPower" -Method Put -Headers $headers -ContentType 'application/json; charset=utf-8' `
    -Body (@{ center = 500; sigma = 4; rules = @('WE1', 'WE2', 'WE3', 'WE4') } | ConvertTo-Json)

$body = @{
    source = 'Simulation'
    runId = 'baseline-seed1'
    records = @(
        @{ equipmentCode = 'Etch-01'; parameter = 'RfPower'; value = 501.2; measuredAt = '2026-01-01T01:15:00Z'; lotId = 'L0001' },
        @{ equipmentCode = 'Etch-01'; parameter = 'RfPower'; value = 513.0; measuredAt = '2026-01-01T02:30:00Z'; lotId = 'L0002' }
    )
} | ConvertTo-Json -Depth 3
Invoke-RestMethod "$api/api/imports/sensor-readings" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $body
Invoke-RestMethod "$api/api/alarms?status=Open&equipmentCode=Etch-01" -Headers $headers
```

**센서값 수집**

- 본문은 다른 대량 가져오기와 같이 `source`, `runId`, `records`(1~5,000건)입니다. 한 건은 `equipmentCode`, `parameter`, `value`, `measuredAt`, `lotId`(선택, 64자 이하)입니다. 더 많은 값은 5,000건씩 나눠 보냅니다.
- 한 건이라도 틀리면 아무것도 저장하지 않고 `400`과 틀린 기록의 위치 `index`(0부터)를 돌려줍니다. 같은 설비·항목·시각·`runId`의 값이 요청 안이나 DB에 이미 있어도 `400`입니다. `runId`가 다르면 같은 시각이어도 됩니다(시뮬레이션 반복 실행).
- 응답은 `{ imported, evaluated, violations, alarmsCreated, alarmsUpdated }`입니다. `evaluated`는 판정한 점 수, `violations`는 규칙 위반 수(한 점이 여러 규칙을 어기면 각각 셈)입니다.
- 요청 크기와 관계없이 쿼리 수가 일정합니다(설비, 잠금, 중복 검사, 관리 한계, 최근 7점, Open 알람 각 1번, 그리고 묶음 저장). 최근 7점은 `(EquipmentId, Parameter, MeasuredAt, RunId)` 고유 인덱스를 거꾸로 읽어 설비·항목마다 7행만 가져옵니다.
- 같은 설비의 센서값 수집과 알람 확인·닫기는 설비별 잠금(`sp_getapplock`)을 잡고 차례로 처리합니다. 15초 안에 잠금을 얻지 못하면 `503`이며 다시 시도합니다.

**조회**

- 센서값은 측정 시각 순(`from` 이상 `to` 미만)이고, 알람은 위반 점의 측정 시각(`measuredAt`) 기준 최근 것부터입니다. `runId`를 생략하면 모든 출처를 돌려줍니다.
- 응답은 `{ items, page, pageSize, totalCount }`입니다. `page`는 1부터 셉니다. `pageSize` 기본값과 최대값은 센서값 1,000·5,000건, 알람 100·1,000건입니다.

**관리 한계와 규칙**

UCL은 `center + 3σ`, LCL은 `center − 3σ`입니다. `sigma`는 0보다 커야 하고, `rules`는 `WE1`~`WE4` 중 중복 없이 고릅니다. 빈 배열이면 판정하지 않습니다. 관리 한계가 없는 설비·항목의 값은 저장만 합니다. 한계를 바꾸면 그 뒤에 수집되는 값부터 새 한계로 판정합니다(이전 7점의 구역도 새 한계로 다시 계산).

점마다 z = (값 − center) ÷ σ를 계산해 다음 규칙(Western Electric rules)으로 판정합니다.

| 규칙 | 위반 조건 | 잡아내는 것 |
|---|---|---|
| `WE1` | 1점이 ±3σ 밖 (\|z\| > 3) | 큰 단발성 이상 |
| `WE2` | 연속 3점 중 2점이 같은 쪽 2σ 밖 | 중간 크기의 평균 이동 |
| `WE3` | 연속 5점 중 4점이 같은 쪽 1σ 밖 | 작은 평균 이동 |
| `WE4` | 연속 8점이 center의 같은 쪽 | 서서히 변하는 치우침(drift) |

- 판정은 설비·항목·`runId`별로 시간 순서대로 합니다. 서로 다른 시뮬레이션 실행의 값이 한 흐름에 섞이지 않게 하려는 것입니다.
- 새 점이 패턴을 완성할 때만 위반입니다. 즉 WE1~WE3은 새 점 자체가 해당 σ 밖이어야 하고, 패턴이 이어지는 동안에는 점마다 한 번씩 셉니다. 경계값(정확히 3σ, 2σ, 1σ, center)은 "밖"이나 "같은 쪽"이 아닙니다.
- WE2·WE3은 기록 초반에 점이 창 크기보다 적으면 있는 점만 봅니다(첫 두 점이 모두 2σ 밖이면 WE2). WE4는 8점이 쌓여야 판정합니다.
- **요청을 넘어 판정합니다.** DB에 있는 최근 7점과 이번 요청의 값을 합쳐 시각 순으로 정렬한 뒤 판정하므로, 10만 건을 시각 순서대로 5,000건씩 나눠 보내도 한 번에 판정한 것과 결과가 같습니다. 요청 안의 순서는 상관없습니다.
- **늦게 도착한 값:** DB에 이미 있는 가장 늦은 값보다 이르거나 같은 시각의 값은 저장만 하고 판정하지 않습니다. 이미 판정한 과거 구간에 알람을 소급해 만들지 않기 위해서입니다. 저장된 늦은 값도 이후 판정의 이전 7점에는 시각 순서대로 들어갑니다. 따라서 시뮬레이션 결과는 시각 순서대로 나눠 보내는 것이 좋습니다.

**알람 생명주기**

```text
위반 → Open ──acknowledge──▶ Acknowledged ──close(action)──▶ Closed
          └──────────────close(action)──────────────────────▶
```

- 위반이 생기면 `Open` 알람을 만듭니다. 같은 설비·항목·규칙·`runId`에 `Open` 알람이 이미 있으면 새로 만들지 않고 `occurrences`를 늘리고 `lastValue`, `lastMeasuredAt`을 최근 위반으로 바꿉니다. `value`, `measuredAt`은 처음 위반한 점입니다. DB에도 `Status = 'Open'`인 행에 대한 필터 고유 인덱스가 있어 `Open` 알람이 둘 생기지 않습니다.
- 확인(`acknowledge`)은 `Open` 알람만 할 수 있고, 닫기(`close`)는 `Open`이나 `Acknowledged` 알람에 조치 내용(500자 이하, 필수)을 적어서 합니다. 상태가 맞지 않으면 `409`, 없는 알람은 `404`입니다.
- 확인된 알람은 중복 방지 대상이 아닙니다. 확인한 뒤에도 위반이 이어지면 새 `Open` 알람이 생기므로, 확인 후에도 이상이 계속되는지 알 수 있습니다.
- 알람에는 위반한 센서값의 `source`, `runId`가 붙습니다. 응답 항목은 `id, equipmentId, equipmentCode, parameter, rule, value, measuredAt, lastValue, lastMeasuredAt, occurrences, status, createdAt, acknowledgedBy, acknowledgedAt, closedBy, closedAt, action, source, runId`입니다.

**실제 FAB에서는**

실제 FAB의 FDC(Fault Detection and Classification) 시스템은 설비가 보내는 수백 개의 센서 신호를 웨이퍼·스텝 단위로 모아 요약값(평균, 최대, 기울기 등)을 만들고, 이 값을 SPC 관리도나 다변량 모델로 감시합니다. 위반이 나면 OCAP(Out of Control Action Plan)에 따라 설비를 멈추거나(interlock) 로트를 보류하고, 엔지니어가 원인을 찾아 조치한 뒤 알람을 닫습니다. 이 API는 그중 "요약값 → 관리 한계 → 규칙 판정 → 알람 확인·조치 기록"만 단순화해 보여 줍니다. 관리 한계는 실제로는 안정 구간의 데이터로 계산하지만 여기서는 사람이 정해 넣고, 설비 자동 정지·로트 보류·다변량 분석·Run-to-Run 보정은 다루지 않습니다.

사용자 역할은 `SystemAdministrator`, `ProductionManager`, `Operator`, `MaintenanceTechnician` 중 하나입니다. 이미 있는 사용자 이름(대소문자 구분 없음)은 `409`, 비밀번호 조건 미달이나 알 수 없는 역할은 `400`입니다.

```powershell
Invoke-RestMethod "$api/api/users" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' `
    -Body (@{ userName = 'tech-kim'; password = '<8자 이상, 대소문자·숫자·기호 포함>'; role = 'MaintenanceTechnician' } | ConvertTo-Json)
```

조회 권한은 시스템 관리자, 생산관리자, 현장 작업자, 정비 담당자에게 부여합니다. 등록은 `201 Created`와 조회 URL을 반환합니다. 잘못된 입력은 `400`, 인증 정보 누락은 `401`, 권한 부족은 `403`, 설비를 찾을 수 없으면 `404`입니다. `409`는 설비 코드가 중복되거나, 조회한 뒤 다른 사용자가 먼저 수정해 `rowVersion`이 달라진 경우입니다. 이때는 다시 조회한 값으로 수정합니다. 액세스 토큰 유효기간은 30분이며 만료되면 다시 로그인합니다.

## 코드에서 요청 따라가기

1. `Program.cs`는 요청을 처리할 컨트롤러, 인증 방식, EF Core 연결을 등록합니다. 의존성 주입을 사용하므로 컨트롤러는 DB 연결을 직접 만들지 않고 `FactoryOpsDbContext`를 전달받습니다.
2. `EquipmentController.cs`의 `Create`는 `EquipmentRequest`로 입력값을 받고 `EquipmentItem`으로 변환합니다. ASP.NET Core는 메서드 실행 전에 관리자 권한과 요청 형식을 확인합니다.
3. `FactoryOpsDbContext.cs`는 C# 속성이 SQL Server의 어느 컬럼에 저장되는지 정의합니다. `SaveChangesAsync()`가 저장을 요청하면 DB의 고유 인덱스가 코드 중복을 검사합니다. `photo-001`은 저장 전에 `PHOTO-001`로 변환합니다.
4. 목록 조회에서는 LINQ의 `OrderBy()`가 SQL 정렬로 변환됩니다. `await`를 사용하면 서버는 DB 응답을 기다리는 동안 요청을 처리하던 스레드를 다른 작업에 사용할 수 있습니다.

## 통합 시험

```powershell
docker compose run --rm --build test
```

xUnit 테스트는 HTTP 요청을 통해 로그인, 설비 등록·수정·조회, 설비 그룹·베이 입력 검증, 설비 상태 기록·기간 조회, 고장·PM 기록과 MTBF·MTTR 계산, 대량 가져오기와 데이터 출처, E10 상태 요약, 센서값 수집·조회와 SPC 알람(요청을 넘는 판정, 중복 방지, 알람 상태 변경), 동시 요청의 중복·겹침, 권한 처리를 확인합니다. `SpcRuleTests`는 DB 없이 WE1~WE4 계산과 나눠 보낸 요청의 판정 결과가 같은지 확인합니다. `HoldRuleTests`는 DB 없이 로트 보류의 판정과 단계 순서를 확인합니다. `MigrationTests`는 시험마다 새 DB를 만들어 `SemiconductorEquipmentGroups` 마이그레이션이 옛 설비가 있을 때 중단되고 DB를 그대로 두는지 확인한 뒤 그 DB를 지웁니다. API 개발 DB와 분리된 `FactoryOpsTests` SQL Server DB를 사용합니다.

## DB 스키마 변경 (EF Core 마이그레이션)

API는 개발 환경에서 시작할 때 `MigrateAsync()`로 아직 적용되지 않은 마이그레이션을 DB에 반영합니다. 마이그레이션 파일은 `src/FactoryOps.Api/Data/Migrations`에 있습니다.

모델(`FactoryOpsDbContext`, 엔티티)을 바꾼 후 프로젝트 루트에서 새 마이그레이션을 만듭니다. 이 명령은 DB에 연결하지 않으므로 연결 문자열은 형식만 맞으면 됩니다.

```powershell
dotnet tool restore
$env:ConnectionStrings__FactoryOps = 'Server=localhost;Database=DesignTime'
dotnet ef migrations add <변경_이름> --project src/FactoryOps.Api --output-dir Data/Migrations
Remove-Item Env:ConnectionStrings__FactoryOps
```

생성된 마이그레이션 코드를 검토한 뒤 `docker compose up -d --build`로 API를 다시 시작하면 개발 DB와 테스트 DB에 반영됩니다.

### `SemiconductorEquipmentGroups` 마이그레이션과 기존 설비

설비 종류를 `Cnc`, `Conveyor`에서 반도체 설비 그룹으로 바꾸는 마이그레이션은 `Equipment` 테이블에 행이 하나라도 있으면 다음 오류로 중단합니다. 옛 종류를 반도체 그룹으로 옮길 기준이 없고 베이 값도 없기 때문에, 행을 몰래 지우거나 임의의 그룹으로 바꾸지 않기로 했습니다. 마이그레이션은 트랜잭션 안에서 실행되므로 중단되면 DB는 이전 상태 그대로입니다.

```text
Equipment has rows with the old types (Cnc, Conveyor). Delete or re-register them ...
```

이전 버전에서 설비를 등록했거나 통합 시험을 실행했다면 개발 DB(`FactoryOps`)와 시험 DB(`FactoryOpsTests`)에 옛 설비가 남아 있습니다. 개발 데이터를 버려도 된다면 `docker compose down -v`로 볼륨을 지우고 다시 시작합니다. 남겨야 할 설비가 있다면 코드·이름을 따로 적어 두고 행을 삭제한 뒤, API로 새 그룹과 베이를 지정해 다시 등록합니다.

마이그레이션 도입 전에 `EnsureCreatedAsync()`로 만든 DB에는 마이그레이션 이력이 없어 API 시작이 실패합니다. 이 경우 개발 데이터를 버려도 된다면 `docker compose down -v`로 볼륨을 지우고 다시 시작합니다.
