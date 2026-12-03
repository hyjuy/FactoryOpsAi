# FactoryOps AI

가상의 반도체 FAB 구간을 위한 생산·정비 관리 및 분석 프로젝트입니다. 목표와 로드맵은 [계획서](docs/PLAN.md)에 있습니다.

현재 API는 설비 정보 등록·수정·조회, 설비 상태(SEMI E10) 기록과 상태별 시간·가용률·가동률 요약, 고장·PM 기록과 MTBF·MTTR 계산, 시뮬레이션 결과 대량 가져오기, 사용자 계정 관리를 제공합니다. 설비는 반도체 설비 그룹과 베이 정보를 가집니다.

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

xUnit 테스트는 HTTP 요청을 통해 로그인, 설비 등록·수정·조회, 설비 그룹·베이 입력 검증, 설비 상태 기록·기간 조회, 고장·PM 기록과 MTBF·MTTR 계산, 대량 가져오기와 데이터 출처, E10 상태 요약, 동시 요청의 중복·겹침, 권한 처리를 확인합니다. `MigrationTests`는 시험마다 새 DB를 만들어 `SemiconductorEquipmentGroups` 마이그레이션이 옛 설비가 있을 때 중단되고 DB를 그대로 두는지 확인한 뒤 그 DB를 지웁니다. API 개발 DB와 분리된 `FactoryOpsTests` SQL Server DB를 사용합니다.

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
