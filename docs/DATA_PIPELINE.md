# 데이터 파이프라인: 시뮬레이션 → FactoryOps → SQL·pandas (9단계)

> **모든 운영 데이터는 SimPy 시뮬레이션으로 만든 합성 데이터다.** 실제 FAB 기록이 아니며, FactoryOps에는 `Source = Simulation`과 `RunId`를 붙여 수작업 기록과 구분한다 (계획서 원칙 6).

## 1. 무엇을 보여주나

계획서의 흐름 **설계 → 운영 데이터 수집 → 분석**을 실제로 잇는다. 시뮬레이션 결과를 운영 시스템(FactoryOps API)에 "운영 기록"으로 넣고, 분석은 운영 DB에서 SQL로 다시 꺼내 한다. 같은 지표를 세 곳에서 따로 계산해 서로 맞는지 확인한다.

| 출처 | 계산 방법 |
|---|---|
| 시뮬레이션 (정답) | 시뮬레이션 CSV를 pandas로 직접 계산 (`pipeline/metrics.py`) |
| SQL | SQL Server에서 `analysis/sql/*.sql` 실행 (`pipeline/analyze_db.py`) |
| API | FactoryOps의 MTBF·MTTR API(`reliability`), E10 상태 요약 API(`state-summary`, #21) |

## 2. 구조

```mermaid
flowchart LR
    subgraph SIM["analysis/sim.py (SimPy)"]
        S1[e10_state_log.csv<br/>상태 구간]
        S2[maintenance_log.csv<br/>고장·PM 구간]
    end
    subgraph LOAD["pipeline/load_run.py"]
        L1[설비 확인·등록<br/>code=tool_id, bay=그룹]
        L2[구간 → 상태 시작 기록<br/>5,000건 묶음]
        L3[멱등성 검사<br/>같은 runId는 건너뜀]
    end
    subgraph API["FactoryOps API (ASP.NET Core)"]
        A1[POST /api/imports/*]
        A2[GET reliability<br/>GET state-summary]
    end
    DB[(SQL Server<br/>EquipmentStateEvents<br/>MaintenanceRecords<br/>Source, RunId)]
    subgraph ANA["pipeline/analyze_db.py"]
        Q[analysis/sql/*.sql<br/>pymssql → pandas]
        C{세 출처 비교}
        R[output/pipeline/<br/>CSV·PNG]
    end
    S1 --> L2
    S2 --> L2
    L1 --> A1
    L2 --> A1
    L3 --> A1
    A1 --> DB
    DB --> Q --> C
    DB --> A2 --> C
    S1 -- pandas 정답 --> C
    S2 -- pandas 정답 --> C
    C --> R
```

### 적재 규칙 (`load_run.py`)

- **설비:** 시뮬레이션 `tool_id`를 그대로 설비 코드로 쓴다(`Photo-01` → API가 `PHOTO-01`로 저장). 그룹은 `type`, 베이는 그룹 이름 대문자(`PHOTO`). 이미 있는 설비의 그룹이 다르면 멈춘다.
- **상태:** CSV는 구간(start~end)이고 FactoryOps는 "이 시각부터 이 상태" 기록이므로 구간의 시작 시각만 보낸다. 마지막 구간의 끝은 저장되지 않으므로 분석할 때 기간 끝을 run 끝 시각으로 준다.
  - 초 단위 반올림으로 길이가 0이 된 구간은 버린다 (같은 설비·같은 시각 기록은 API가 `409`로 거절). 버린 뒤 앞뒤 상태가 같으면 하나로 합친다. 기준 run에서 각각 2건.
  - 구간 사이에 빈틈이나 겹침이 있으면 상태 시간이 틀어지므로 오류로 멈춘다.
- **고장·PM:** `kind`, `cause`(고장만), 시작·종료 시각을 그대로 보낸다. PM의 `pm_name`은 `note`에 `PM weekly`처럼 적는다. 길이가 0인 기록(수리 0.5초 미만)은 API가 거절하므로 빼고 개수를 알린다.
- **시각:** 시뮬레이션 시각에는 오프셋이 없어 UTC로 보고 `Z`를 붙인다.
- **묶음:** 요청 하나에 5,000건 이하(`--chunk`). 묶음 하나는 서버에서 한 트랜잭션이다.

### 멱등성 (같은 명령을 다시 실행해도 안전)

적재 전에 설비마다 run 기간의 상태·고장·PM 기록을 조회한다.

- 같은 `runId`이고 (설비, 시작 시각)이 같은 기록은 **이미 적재된 것으로 보고 건너뛴다.** 그래서 두 번 실행해도 중복이 생기지 않고, 중간에 끊긴 적재(앞 묶음만 저장됨)는 다시 실행하면 남은 것만 넣는다.
- run 기간에 **다른 출처(수작업 또는 다른 `runId`) 기록이 있으면 멈춘다.** 같은 설비·기간에 두 run이 섞이면 상태 시간과 MTBF가 두 배로 잡히기 때문이다. 다른 run은 빈 DB나 겹치지 않는 기간에 넣는다.
- "runId가 있으면 통째로 건너뛰기"보다 조회가 많지만(설비 17대 × 3번), 끊긴 적재를 이어서 할 수 있어 이 방식을 골랐다.

## 3. 실행

```powershell
# 0) API와 DB 실행 (README 참고). SQL Server 포트를 호스트에 열려면 compose override로 db에 ports를 추가한다.
docker compose up -d --build

# 1) 시뮬레이션 run 하나를 로그와 함께 만든다 (기준 22로트/일, 시드 1, warm-up 30일 제외 180일)
python -c "import sys; sys.path.insert(0,'analysis'); from params import load_params; from sim import SimConfig, simulate, write_logs; c=SimConfig(seed=1, log_states=True, log_maintenance=True); r,f=simulate(load_params(), c); print(write_logs(f, 'runs/base-seed1', from_h=c.warmup_h))"

# 2) 적재. 비밀번호는 명령줄에 쓰지 않고 환경 변수로 준다
$env:FACTORYOPS_API = 'http://localhost:5080'
$env:FACTORYOPS_ADMIN_USERNAME = 'factory-admin'
$env:FACTORYOPS_ADMIN_PASSWORD = (Get-Credential -UserName 'factory-admin').GetNetworkCredential().Password
python analysis/pipeline/load_run.py runs/base-seed1 --run-id base-seed1 --dry-run   # 변환만
python analysis/pipeline/load_run.py runs/base-seed1 --run-id base-seed1

# 3) 분석과 세 출처 비교 (SQL 접속 정보도 환경 변수)
$env:FACTORYOPS_SQL_SERVER = 'localhost'; $env:FACTORYOPS_SQL_PORT = '1433'
$env:FACTORYOPS_SQL_PASSWORD = (Get-Credential -UserName 'sa').GetNetworkCredential().Password
python analysis/pipeline/analyze_db.py runs/base-seed1 --run-id base-seed1
```

- `analyze_db.py`는 세 출처 중 하나라도 어긋나면 종료 코드 1을 돌려준다. `--no-api`, `--no-sql`로 한쪽을 뺄 수 있다.
- SQL 파일은 `@RunId`, `@From`, `@To` 변수만 쓴다. SSMS에서 직접 돌릴 때는 맨 위에 `DECLARE`를 붙인다.
- 테스트: `pytest analysis` (네트워크·DB 없이 가짜 API로 확인). SQL 파일을 실제 스키마에서 확인하려면 `FACTORYOPS_IT_SQL=1`과 위 SQL 환경 변수를 주고 `pytest analysis/tests/test_pipeline_db.py`.

| 파일 | 내용 |
|---|---|
| `analysis/pipeline/client.py` | API 클라이언트 (로그인, bearer 토큰, 401이면 다시 로그인) |
| `analysis/pipeline/transform.py` | CSV → 설비·상태·고장·PM 기록 |
| `analysis/pipeline/load_run.py` | 적재 CLI |
| `analysis/pipeline/metrics.py` | 정답 계산과 세 출처 비교 |
| `analysis/pipeline/analyze_db.py` | SQL 실행, API 조회, 비교, 보고서 |
| `analysis/sql/e10_state_hours.sql` | 설비·그룹별 E10 상태 시간, 가용률, 가동률 (`LEAD`, `GROUPING SETS`) |
| `analysis/sql/reliability.sql` | 설비·그룹별 MTBF·MTTR (API와 같은 정의) |
| `analysis/sql/downtime_pareto.sql` | 정지 원인 파레토 (고장 원인별 + PM, 누적 비율) |

## 4. 결과 (기준 run `base-seed1`)

기준 설정(하루 22로트, FIFO), 시드 1, 측정 기간 2026-01-31 ~ 2026-07-30 (180일, warm-up 30일 제외), 설비 17대.

### 적재

| 항목 | 값 |
|---|---|
| 상태 구간 (CSV) | 62,366행 → 상태 기록 62,362건 (길이 0 구간 2건 제외, 같은 상태 2건 합침) |
| 고장·PM 기록 | 923건 (고장 402, PM 521) |
| 요청 | 상태 13묶음(5,000건씩), 고장·PM 1묶음, 16~89초 (PC 부하에 따라) |
| 다시 실행 | 이미 있음 62,362 / 923건, 적재 0건 (3초) |
| 다른 runId로 같은 기간 적재 | 다른 출처 기록 63,285건이 있어 멈춤 (종료 코드 1) |

### 세 출처 비교 (`output/pipeline/agreement_summary.csv`)

설비 17대 + 그룹 5개 = 22행마다 비교했다. 허용 오차는 1e-6 (상대) 또는 1e-6시간.

| 표 | 지표 | SQL 대 정답 | API 대 정답 |
|---|---|---|---|
| E10 상태 | 상태별 시간 6개, 전체 시간, 가용률, 가동률 | 22행 모두 일치 (최대 차이 1.8e-12h) | 22행 모두 일치 (최대 1.5e-11h). 설비 행은 `GET /api/equipment/state-summary?type=&from=&to=&runId=` 값 그대로, 그룹 행은 API의 설비별 시간을 더해 같은 공식으로 계산 |
| MTBF·MTTR | 기간 시간, 고장·PM 시간, 가동 시간, 고장 건수, 수리 시간, MTBF, MTTR | 22행 모두 일치 (최대 3.6e-12h) | 22행 모두 일치 (설비별 `GET /api/equipment/{id}/reliability`, 그룹별 `GET /api/equipment/reliability`) |
| 정지 파레토 | 원인별 건수, 시간 | 44행 모두 일치 | 고장 원인 31행 모두 일치 (그룹별 `failuresByCause`, PM은 API에 없음) |

차이는 부동소수점 반올림뿐이다. 즉 (1) 적재 중에 기록이 빠지거나 바뀌지 않았고, (2) SQL과 API가 README에 적은 정의를 똑같이 구현했다.

### 그룹별 지표 (SQL)

| 그룹 | 가용률 | 가동률 (E10) | 가용 시간 대비 가동률 | 고장 건수 | MTBF (h) | MTTR (h) | 설정값 MTBF / MTTR |
|---|---|---|---|---|---|---|---|
| Clean | 0.894 | 0.655 | 0.732 | 57 | 135.6 | 2.68 | 168 / 3.70 |
| Deposition | 0.857 | 0.687 | 0.802 | 88 | 168.4 | 7.25 | 168 / 7.56 |
| Photo | 0.867 | 0.744 | 0.858 | 93 | 161.3 | 11.44 | 168 / 11.76 |
| Etch | 0.886 | 0.687 | 0.775 | 117 | 163.7 | 4.09 | 168 / 3.86 |
| Metrology | 0.965 | 0.458 | 0.475 | 47 | 177.4 | 0.62 | 168 / 0.59 |

- **가동률이 두 가지다.** SEMI E10 가동률(state-summary API와 같음)은 생산 시간 ÷ 운영 시간(전체 − NonScheduled)이고, `analysis/README.md`의 시뮬레이션 "가동률"은 생산 시간 ÷ (생산 + 대기)다. Capacity 계산의 부하 비교에는 뒤의 것을, 설비가 실제로 생산에 쓰인 비율에는 앞의 것을 쓴다. 가용률은 둘 다 (생산 + 대기 + 엔지니어링) ÷ 운영 시간이다.
- 가용률과 가용 시간 대비 가동률은 `analysis/README.md` 4장의 시뮬레이션 값(Photo 가용률 0.868, 가동률 0.859)과 같은 수준이다. 이번 값은 시드 1 한 번이다.
- MTBF·MTTR은 설정값의 표본 추정이다. 고장이 그룹당 50~120건이라 ±15~25%는 우연 변동이다 (Clean MTBF 135.6h는 57건으로 추정한 값).
- 시뮬레이션의 고장 시계는 PM 동안 멈추므로, API 정의(기간 − 고장 − PM 시간 ÷ 건수)가 설정값 MTBF와 같은 기준이다.

![그룹별 E10 상태](../analysis/output/pipeline/e10_state_by_group.png)

### 정지 원인 파레토

![정지 원인 파레토](../analysis/output/pipeline/downtime_pareto.png)

- 정지 시간의 72%(6,043h)가 PM이다. 고장은 원인 7종 합계 2,363h.
- 병목인 Photo만 보면 PM 53%, 그다음 **Transfer 13%(302h), Mechanical 12%(264h)**. Photo는 MTTR이 길어(11.4h) 고장 한 건의 손실이 크므로, 반송·기계 고장 대응이 PM 다음으로 효과가 크다.
- 원인 비율은 `fab_params.yaml`의 `failure_causes` 가정(SMT2020에 원인 분류가 없어 정한 값)에서 나온다. 분석 방법을 보여주는 것이며 실제 FAB의 원인 분포가 아니다.

### 두 기록끼리의 일관성 (`e10_vs_maintenance.csv`)

같은 run 안에서 E10 상태 시간과 고장·PM 기록 시간을 비교했다.

| 그룹 | E10 고장 시간 | 고장 기록 시간 | E10 PM 시간 | PM 기록 시간 |
|---|---|---|---|---|
| Clean | 152.76 | 152.76 | 762.92 | 760.56 |
| Deposition | 637.90 | 637.90 | 1,824.51 | 1,824.51 |
| Photo | 1,073.87 | 1,064.04 | 1,216.63 | 1,216.63 |
| Etch | 478.76 | 478.76 | 1,981.93 | 1,966.02 |
| Metrology | 29.33 | 29.33 | 275.20 | 275.20 |

차이(Clean PM 2.36h, Etch PM 15.91h, Photo 고장 9.83h)는 run 경계 효과다. 시뮬레이션은 측정 시작 전에 시작했거나 끝날 때 진행 중이던 고장·PM은 기록하지 않지만, 상태 로그에는 그 구간이 들어 있다 (예: Clean-01은 측정 시작 시각에 PM 중이었고 2.36h 뒤에 끝났다). 경계 밖에서는 두 기록이 정확히 같다.

## 5. 한계와 다음 일

- **합성 데이터:** 고장 간격·수리 시간 분포, 원인 비율은 모두 가정이다. 실제 설비 로그의 잡음(누락, 지연 기록, 시각 오류)은 없다.
- **한 DB에 한 기간 한 run:** 상태 기록은 설비·시각이 같으면 하나뿐이고 고장·PM은 겹칠 수 없으므로, 같은 기간의 여러 run(시드, 시나리오)은 한 DB에 함께 넣지 못한다. 여러 run을 비교하려면 DB를 나누거나 run마다 기간을 옮겨야 한다.
- **state-summary API는 `runId`를 줘야 한다:** `runId`를 빼면 RunId가 없는 기록(수작업)만 센다. `analyze_db.py`는 항상 `runId`를 준다.
- **API MTBF는 runId를 거르지 않는다:** 그룹 MTBF API는 그 그룹에 등록된 모든 설비와 기록을 쓴다. DB에 시뮬레이션 설비·기록만 있을 때만 SQL(runId로 거름)과 같다.
- **로트 기록(lot_log.csv):** 11단계 결정대로 FactoryOps에는 넣지 않는다. 사이클 타임 분해(시나리오 2)는 CSV로 한다.
- 상태 기록 조회 API에 페이지 나누기가 없어, 멱등성 검사가 설비당 상태 기록(약 3,700건)을 한 번에 받는다. 기간이 훨씬 길어지면 나눠 조회해야 한다.
