# B03 · 웨이퍼 실측·예측값 저장과 재측정 안내

BOSCH 공개 실측 자료([Zenodo 17122442](https://doi.org/10.5281/zenodo.17122442), CC BY 4.0)의 웨이퍼 값과 깊이 모델의 예측값을 **출처를 구분해** DB에 저장한다. 화면은 목표 깊이에서 벗어날 것 같은 웨이퍼를 골라 "직접 재라"고 알려 준다.

목표 43.7 µm와 허용 폭 ±0.2 µm는 자료에 없는 **연습용 값**이다.

![재야 할 웨이퍼 화면](../img/b03-wafers.png)

그림은 E05에서 "고친 깊이"와 "점화 실패" 칸을 더하기 전 화면이다.

## 1. 저장 구조

표 `WaferResults`의 한 줄은 웨이퍼 한 장의 값 하나다.

| 열 | 내용 |
|---|---|
| `EquipmentId` | 식각 설비. 적재 프로그램은 `ETCH-BOSCH-01`을 쓴다 |
| `RunId` | 실측 자료 이름 또는 모델 이름 |
| `LotId`, `WaferNo` | 원본의 날짜와 웨이퍼 번호. 이 자료의 로트 이름은 날짜다 |
| `Recipe` | `BOSCH-SF6-C4F8-100CYC`. 원본의 공정 설명(SF6/C4F8 100사이클)을 보고 붙인 이름이다 |
| `Parameter`, `Value` | 항목과 값 |
| `Source` | `Measured`(실측) 또는 `Model`(모델 예측이나 계산한 값) |

| 출처 · `RunId` | 항목 | 건수 |
|---|---|---:|
| `Measured` · `bosch-zenodo-17122442` | SF6 시간 1개 + OES 요약 12개, 96장 | 1,248 |
| 〃 | 89점 평균 깊이(`MeasuredDepth`), 잰 88장 | 88 |
| 〃 | 점화 실패 횟수(`FailedStrikes`), 96장. 장비 기록에서 셌다 | 96 |
| `Model` · `b06-ridge-leave-lot-out` | 예측 깊이, 90% 예측 범위의 반폭, 이상 공정 표시, 88장 | 264 |
| `Model` · `e2-gauge-repair` | 고친 깊이(`CorrectedDepth`), 두께가 튄 지점 수(`GaugeJumpPoints`), 88장 | 176 |
| 합계 | | **1,872** |

점화 실패와 고친 깊이는 E05에서 더한 272건이다. 계산 방법과 근거는 [E_EQUIPMENT.md](E_EQUIPMENT.md)에 있다. 고친 깊이는 실측이 아니라 **계산값**이며, 원래의 `MeasuredDepth`는 바꾸지 않았다.

- 항목마다 출처가 하나로 정해져 있다. 예측값을 실측으로 보내면 API가 거부하고, DB의 CHECK 제약도 같은 규칙을 지킨다.
- (설비, `RunId`, 로트, 웨이퍼, 항목)은 고유 키다. 요청 하나는 한 트랜잭션이라 한 건이라도 틀리거나 이미 있으면 전부 저장하지 않는다.
- OES 요약은 F(685.6·703.75 nm)와 C2(516.5 nm) 발광선에서 배경을 뺀 세기와 log(F/C2)의 중앙값·사분위 범위를 SF6 구간과 C4F8 구간에서 따로 구한 것이다. 계산과 시간 정렬은 [B02](B02_OES_ALIGNMENT.md)에 있다.
- 기존 센서값(`SensorReadings`, 압력·RF 전력)과는 다른 표다. 원본에 믿을 수 있는 처리 시각이 없어 시각 대신 로트와 웨이퍼 번호로 구분한다.

## 2. API와 화면

| 메서드·경로 | 동작 | 권한 |
|---|---|---|
| `POST /api/imports/wafer-results` | 웨이퍼 값 저장 (최대 5,000건) | 시스템 관리자 |
| `GET /api/equipment/{id}/wafer-results` | 저장된 값 조회 (`runId`, `lotId`, `parameter`, `page`, `pageSize`) | 네 가지 업무 역할 |
| `GET /api/equipment/{id}/depth-review` | 재야 할 웨이퍼 판단 (`modelRunId`, `measuredRunId`, `goal`, `tolerance` 필수, `correctedRunId` 선택) | 네 가지 업무 역할 |
| `/wafers.html` | 로그인 후 로트별 그림과 표 | 자료는 로그인해야 보인다 |

판단 규칙: 예측 깊이가 `goal ± tolerance`를 벗어나거나, B06의 이상 공정 규칙에 걸리면 "재기"다. 90% 예측 범위는 그림에만 보이고 판단에는 쓰지 않는다.

`depth-review`는 `failedStrikes`, `correctedDepth`, `gaugeJumpPoints`도 돌려준다. `correctedRunId`를 보내지 않으면 뒤의 두 값은 비어 있다. **세 값은 참고 정보이고 판단에 쓰지 않는다.** "점화 2회 이상 실패하면 재기"를 더해 보니 ±0.2 µm에서 5장을 더 재고 놓친 웨이퍼는 7장에서 6장이 됐다. 아무거나 더 재는 것과 차이가 없어 채택하지 않았다.

## 3. 다시 실행하기

PowerShell, 저장소 루트. Docker Desktop을 먼저 켠다. `-p factoryops-b03`은 평소 쓰는 개발 DB와 **다른 DB**를 쓰게 하므로 빠뜨리지 않는다. 평소 API(`factoryopsai-api-1`)가 켜져 있으면 5080 포트가 겹치니 먼저 멈춘다.

```powershell
# 1) .NET 시험 (약 3~4분)
docker compose -p factoryops-b03 run --rm --build test

# 2) API와 DB 실행. DB 시험(6번)을 위해 DB 포트도 내 PC에만 연다
Set-Content "$env:TEMP\b03-db-port.yaml" "services: { db: { ports: ['127.0.0.1:14333:1433'] } }"
docker compose -p factoryops-b03 -f compose.yaml -f "$env:TEMP\b03-db-port.yaml" up -d --build --wait api

# 3) 파이썬 준비 (처음 한 번)
python -m venv ../venv-analysis
../venv-analysis/Scripts/pip install -r analysis/requirements.txt

# 4) .env의 값을 이 창에서만 쓰는 환경 변수로 옮긴다 (화면에 나오지 않는다)
Get-Content .env | Where-Object { $_ -match '^FACTORYOPS_\w+=' } | ForEach-Object { $k, $v = $_ -split '=', 2; Set-Item "env:$k" $v.Trim().Trim("'`"") }

# 5) 적재. 두 번 실행해도 된다
$env:PYTHONUTF8 = '1'
../venv-analysis/Scripts/python analysis/pipeline/load_wafers.py --dry-run
../venv-analysis/Scripts/python analysis/pipeline/load_wafers.py
../venv-analysis/Scripts/python analysis/pipeline/load_wafers.py

# 6) 적재 단위 시험과 DB 시험
$env:FACTORYOPS_IT_SQL = '1'; $env:FACTORYOPS_SQL_SERVER = '127.0.0.1'; $env:FACTORYOPS_SQL_PORT = '14333'
../venv-analysis/Scripts/python -m pytest analysis/tests/test_load_wafers.py analysis/tests/test_pipeline_db.py -q

# 7) 화면: http://localhost:5080/wafers.html 에서 .env의 관리자 계정으로 로그인

# 8) 끝내기. DB 자료(볼륨)는 남는다
docker compose -p factoryops-b03 stop
```

- 화면 파일을 고친 뒤 예전 화면이 보이면 Ctrl+F5를 누른다. 서버가 캐시 기간을 정해 주지 않아 브라우저가 옛 파일을 계속 쓸 수 있다.
- 5080 포트가 막히면 `netsh interface ipv4 show excludedportrange protocol=tcp`로 Windows가 예약한 범위인지 본다.

## 4. 확인 결과 (2026-12-31, `factoryops-b03` 시험 DB)

| 확인 | 결과 |
|---|---|
| .NET 시험 | 136개 통과, 실패 0, 건너뜀 0 |
| 1회차 적재 | 1,600건 저장 (1,336 + 264), 원본과 다른 값 0건 |
| 2회차 적재 | 새로 저장 0건, 저장된 값 1,600건 그대로 |
| 미지원 항목 `ChamberPressure` | 400 거부, 저장 0건 |
| 예측값을 실측이라고 보냄 | 400 거부, 저장 0건 |
| 실측 1,336건 재전송 | 400 거부, 저장 건수 그대로 |
| 적재 단위 시험 · DB 시험 | 4개 통과 · 3개 통과 |

DB 시험 3개는 기존 분석 SQL이 실제 표에서 실행되는지 보는 읽기 전용 시험이다. `WaferResults`를 보지는 않는다.

화면의 88줄(10개 로트)과 요약 문장을 원본 CSV에서 따로 계산한 값과 비교했다. 세 허용 폭 모두 다른 줄은 0개였다.

| 허용 폭 | 재라고 한 장수 | 실제로 벗어난 장수 | 놓친 장수 |
|---:|---:|---:|---:|
| ±0.2 µm | 61 | 62 | 7 |
| ±0.3 | 49 | 47 | 5 |
| ±0.5 | 26 | 21 | 2 |

±0.2 µm에서 재라고 한 61장 중 55장은 실제로 벗어났고 6장은 범위 안이었다.

**이번에 고친 화면 버그**

1. 허용 폭을 입력만 하고 "다시 계산"을 누르지 않은 채 로트를 바꾸면, 요약 문장이 새 허용 폭과 옛 판단을 섞었다. 이제 마지막으로 계산한 조건만 쓴다.
2. 로그인한 뒤에도 로그인 칸이 남아 있었다. 이제 숨긴다.

**총괄 재확인에서 고친 적재 버그**

처음 적재는 pandas 3.0.5로, 재확인은 고정 버전 3.1.2로 했다. 두 버전은 CSV 소수의 마지막 자리를 다르게 읽어, 자료는 멀쩡한데 233건이 "원본과 다르다"며 멈췄다(가장 큰 상대 차이 3.4×10⁻¹⁶). 이제 상대 오차 1×10⁻¹²까지는 같은 값으로 보고, 두 버전 모두에서 다른 값 0건을 확인했다. 자동 시험도 더했다. 표의 "다른 값 0건"은 이 기준이다.

화면은 저장소에 브라우저 시험 도구가 없어 두 가지 모두 실제 브라우저로 확인했고, 자동 시험은 없다.

### E05에서 더한 값 (2027-01-01)

이 PC에서는 메모리가 부족해 DB를 켜지 않았다. 위 표의 1,600건은 E05 전에 실제 DB로 확인한 기록이다.

| 확인 | 방법 | 결과 |
|---|---|---|
| 적재할 값 | 커밋된 CSV를 읽음 | 1,872건 (1,432 + 264 + 176) |
| 1,600건이 있는 곳에 다시 적재 | 가짜 API | 272건만 새로 저장 |
| 두 번째 적재 | 가짜 API | 새로 저장 0건 |
| 점화 실패 0·1·2·3번 | 적재할 값에서 셈 | 9·63·21·3장 |
| 재기로 표시되는 웨이퍼 (±0.2/0.3/0.5) | 적재할 값과 같은 규칙으로 셈 | 61/49/26장, 그대로 |
| 출처가 틀린 새 항목 거부, 마이그레이션 되돌리기 | .NET 시험을 작성하고 컴파일함 | **실행하지 못함.** CI에서 확인한다 |

마이그레이션 `AddEquipmentFindings`는 CHECK 제약만 바꾼다. 새 항목이 저장된 DB는 그대로 되돌릴 수 없다. SQL Server가 옛 제약에 맞지 않는 값을 찾으면 되돌리기를 멈추기 때문이다. 되돌리려면 먼저 다음을 실행한다. 지운 값은 다시 적재할 수 있다.

```sql
DELETE FROM [WaferResults] WHERE [Parameter] IN ('FailedStrikes', 'CorrectedDepth', 'GaugeJumpPoints');
```

## 5. 한계

- 8번 로트(2024-08-07)와 10번 로트(2024-08-22)는 비교할 당일 9점 측정이 없다. 두 로트의 고친 깊이가 맞는지는 확인하지 못했다.
- 두께가 튄 원인과 점화가 실패한 원인은 확정하지 못했다.

- 예측은 새 웨이퍼를 실시간으로 계산한 것이 아니다. B06에서 미리 계산한 88장의 결과를 넣었다.
- 놓친 7장이 있으므로 "재지 않아도 됨"은 합격 보증이 아니다.
- 목표 ±0.2 µm가 좁아 88장 중 62장이 벗어난다. 측정을 줄이는 효과는 공장의 실제 기준으로 다시 봐야 한다. 비용이나 수율 효과로 바꾸지 않는다.
- 실제 공장 설비와 연결하지 않았고 여러 사용자가 동시에 쓰는 부하도 재지 않았다.
- 깊이를 재지 않은 8장은 예측도 없어 화면에 나오지 않는다.
