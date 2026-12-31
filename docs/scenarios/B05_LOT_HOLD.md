# B05 · 로트 보류와 해제 API

제품 측정값이 관리 한계(평소 흔들리는 범위)를 벗어난 로트를 멈추고, 재측정 → 원인 기록 → 생산 관리자 승인을 거쳐야 풀리게 한다. 멈춘 로트는 다음 설비에 들어가지 못한다. 규칙의 근거는 [B05_HOLD_RULE.md](B05_HOLD_RULE.md)에 있다. 화면은 [B07](B07_MONITOR.md)에 있다.

DB가 필요한 시험은 로컬이 아니라 GitHub CI에서 통과했다(4장).

## 1. 구조

```
POST /api/lot-measurements ── 한계 안 → 저장하지 않고 결과만 돌려줌
                           └─ 한계 밖 → LotHolds 1건 (한계 사본 포함)
AwaitingRemeasure ─remeasure→ AwaitingRecord ─record→ AwaitingApproval ─decide→ Released / Rework / Scrapped
POST /api/imports/lot-events ── 멈춘 로트의 TrackIn·LotCompleted를 거부
```

- `ProductLimits`: 항목별 관리 한계, 규격(넘으면 불량인 선), 두 측정이 맞다고 보는 차이. 숫자는 코드에 없고 API로 정한다. 센서값의 한계(`SpcLimits`)와 다른 표다.
- `LotHolds`: 첫 측정, 한계 사본, 재측정값, 판정값, 원인, 조치, 단계마다 한 사람과 시각, 상태.
- 마이그레이션 `AddLotHolds`는 표 두 개를 더하기만 한다. 되돌리면 두 표와 그 안의 기록이 지워진다.

| 메서드·경로 | 보내는 값 | 권한 |
|---|---|---|
| `GET /api/product-limits` | – | 네 가지 업무 역할 |
| `PUT /api/product-limits/{parameter}` | `controlLower`, `controlUpper`, `specLower`, `specUpper`, `agreeWithin` | 시스템 관리자, 정비 담당자 |
| `POST /api/lot-measurements` | `runId`, `lotId`, `equipmentCode`, `parameter`, `value`, `measuredAt` | 시스템 관리자, 작업자, 정비 담당자 |
| `GET /api/lot-holds` | `status`, `runId`, `lotId`, `page`, `pageSize` | 네 가지 업무 역할 |
| `POST /api/lot-holds/{id}/remeasure` | `value` | 시스템 관리자, 작업자, 정비 담당자 |
| `POST /api/lot-holds/{id}/record` | `cause`, `action` | **정비 담당자만** |
| `POST /api/lot-holds/{id}/decide` | `decision`: `Released`, `Rework`, `Scrapped` | **생산 관리자만** |

## 2. 규칙

- 한계와 같은 값은 안쪽이다. 컴퓨터가 소수를 계산할 때 생기는 아주 작은 오차(값의 1조분의 1)까지는 같은 값으로 본다.
- 두 측정의 차이가 `agreeWithin` 이하면 평균, 넘으면 재측정값이 판정값이다.
- 재측정값이 관리 한계 안이어도 기록과 승인을 거친다.
- 판정값이 규격 안이면 `Released`만, 밖이면 `Rework`나 `Scrapped`만 된다.
- 원인을 기록한 계정은 승인할 수 없다.
- 단계를 건너뛰기, 되풀이하기, 판정에 맞지 않는 결정, 기록한 사람의 승인은 모두 409이고 아무것도 바뀌지 않는다.
- 열린 보류는 한 로트의 **항목마다** 하나다. 두 항목이 벗어나면 보류도 두 건이고, 모두 풀려야 로트가 움직인다. 같은 항목에 이미 있으면 409이다.
- 한계가 없는 항목, 모르는 설비, 시간대가 없는 시각은 400이다.
- 한계를 바꿔도 이미 만든 보류의 판정은 바뀌지 않는다.

### 이벤트를 막는 방법

- 보류의 `measuredAt`과 **같거나 늦은** `TrackIn`, `LotCompleted`를 400으로 거부한다. 요청에 함께 든 이벤트도 모두 저장하지 않는다.
- `Scrapped`가 된 로트는 계속 막고, `Released`나 `Rework`가 되면 받는다.
- 이미 저장된 이벤트를 다시 보내면 보류 중이어도 중복으로 성공한다.
- `LotHold`, `HoldReleased`, `Alarm` 이벤트는 저장만 한다. `HoldReleased` 이벤트로는 보류가 풀리지 않는다. 센서 알람도 보류를 만들지 않는다.
- 보류를 만들고 바꾸는 일과 이벤트 가져오기는 같은 잠금을 잡고 한 번에 하나씩 한다.
- 항목마다 열린 보류가 하나라는 것과 단계를 모두 거쳤다는 것은 DB의 고유 인덱스와 CHECK 제약도 지킨다.

## 3. 다시 실행하기

```powershell
# DB 없이: 판정과 단계 순서 (몇 초)
dotnet test tests/FactoryOps.Api.Tests --filter "FullyQualifiedName~HoldRuleTests"

# 전체 .NET 시험. Docker Desktop을 먼저 켠다. 평소 개발 DB와 다른 DB를 쓴다
docker compose -p factoryops-b05 run --rm --build test
```

## 4. 확인 결과 (2027-01-01)

| 합격 기준 | 상태 | 확인한 방법 |
|---|---|---|
| 1. 경계값 판정 | **충족** | `HoldRuleTests`를 실행 |
| 2. 절차를 어기고 풀린 로트 0건 | **충족** | GitHub CI에서 `LotHoldApiTests` 통과 (PR #72, .NET 183개 통과·실패 0) |
| 3. 보류 중 이벤트 차단 | **충족** | GitHub CI에서 `LotHoldApiTests` 통과 (PR #72, .NET 183개 통과·실패 0) |
| 4. 동시 요청에서 하나만 성공 | **충족** | GitHub CI에서 `LotHoldApiTests` 통과 (PR #72, .NET 183개 통과·실패 0) |
| 5. 센서 알람으로 생긴 보류 0건 | **충족** | GitHub CI에서 `LotHoldApiTests` 통과 (PR #72, .NET 183개 통과·실패 0) |
| 6. 기존 시험 그대로, 새 경고 없음, 남은 모델 변경 없음 | **충족** | 기존 시험 파일은 고치지 않았고 CI에서 모두 통과. 경고는 기존 로그인 패키지의 보안 공지뿐 |
| 7. 문서와 보고서 | **충족** | 이 문서와 [보고서](../reports/2027-01-01-b05-로트-보류-API.md) |

- DB 없이 실행한 시험은 46개이고 모두 통과했다(보류 23개, 기존 SPC 23개).
- 이 PC는 메모리가 부족해 SQL Server를 켜지 않았다. DB 시험은 GitHub CI가 돌렸다.
- 시험이 잘못을 잡는지도 봤다. 기록한 사람 검사, 소수 오차 처리, 규격 검사, 세 단계의 순서 검사를 하나씩 없앴더니 모두 시험이 실패했다.

### 루프

| 바퀴 | 찾은 것 | 고친 것 |
|---|---|---|
| 1 | API와 시험을 만들고 하나씩 대조. API 시험 하나가 같은 설비·같은 시각에 두 실행을 넣어, 보류와 상관없는 B04 규칙에 걸릴 것이었다 | 시험의 시각을 1분 옮김. 막는 확인도 다른 이유로 거부될 수 없는 이벤트로 바꿈 |
| 2 | 승인 단계의 순서 검사를 없애도 시험이 통과했다. 시험이 약했다 | 실제 순서로 진행하며 단계마다 다른 일을 모두 시도하는 시험으로 바꿈 |
| 총괄 검수 | 두 항목이 함께 벗어나면 두 번째 이상이 저장되지 않아 놓칠 수 있었다. 지시서의 "로트마다 하나" 규칙이 잘못이었다 | 보류를 항목마다 열고 시험을 추가 |

## 5. 정해야 할 것

지시서에 답이 없어 임의로 정하지 않았다. 지금 동작을 함께 적는다.

1. **시스템 관리자와 생산 관리자를 함께 가진 계정은?** 지금은 생산 관리자 역할이 있으므로 승인할 수 있다. 계정 API는 역할을 하나만 주므로 평소에는 생기지 않는다.
2. **결정이 끝난 뒤 같은 측정을 다시 보내면?** 새 보류가 생긴다. 이벤트와 달리 측정에는 중복을 가릴 번호가 없다.
3. **재작업한 로트는?** `Rework`가 되면 바로 풀린다. 정말 재작업 설비로 갔는지, 다시 쟀는지는 검사하지 않는다.

## 6. 한계

- 보류는 측정이 들어온 뒤에만 생긴다. 측정이 늦게 오면 이미 저장된 `TrackIn`은 되돌리지 않는다. 재지 않은 로트는 막지 않는다.
- `measuredAt`을 실제보다 늦게 적으면 그 시각 전의 이벤트는 막지 못한다. 모의실험 시각을 쓰므로 현재 시각과 비교하지 않는다.
- 관리 한계 안의 측정값은 저장하지 않는다. 보류 기록만으로는 전체 측정 중 몇 %가 멈췄는지 알 수 없다.
- 보류를 취소하거나 고치는 API, 알림, 설비 정지는 없다.
- 실제 공장 설비와 연결하지 않았다. 한계 값은 현장 자료로 정해야 한다.
