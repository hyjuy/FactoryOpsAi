# E05 작업 지시서 · 설비측 분석 결과를 웨이퍼 화면에 연결

2027-01-01 · 총괄 작성 · 근거: [E_EQUIPMENT.md](../scenarios/E_EQUIPMENT.md), [B03](../scenarios/B03_WAFER_RESULTS.md)

## 목표

`/wafers.html`에서 웨이퍼마다 **점화가 몇 번 실패했는지**와 **튄 측정을 고친 깊이**를 볼 수 있게 한다. 이미 있는 `WaferResults` 표, 적재 프로그램, API, 화면을 넓힌다. 새 표·새 화면·새 라이브러리는 만들지 않는다.

## 넣을 값

| 항목 | 출처 | RunId | 원본 | 건수 |
|---|---|---|---|---:|
| `FailedStrikes` | `Measured` (장비 기록에서 셈) | `bosch-zenodo-17122442` | `analysis/output/e3/attempts.csv`에서 `ok`가 False인 수 | 96 |
| `CorrectedDepth` | `Model` (계산한 값) | `e2-gauge-repair` | `analysis/output/e2/wafers.csv`의 `si_etch_fixed_um` | 88 |
| `GaugeJumpPoints` | `Model` | `e2-gauge-repair` | 같은 파일의 `jump_points` | 88 |

기존 1,600건에 272건을 더해 1,872건이 된다. 기존 값과 `MeasuredDepth`는 바꾸지 않는다.

## 할 일

1. `WaferParameters.BySource`에 항목을 더하고 CHECK 제약 마이그레이션을 EF 도구로 만든다. 되돌리기(`Down`)도 확인한다.
2. `load_wafers.py`의 `build()`에 새 값을 더한다. 두 번 적재해도 새로 저장되는 값은 0건이어야 한다.
3. `depth-review` 응답에 `failedStrikes`, `correctedDepth`, `gaugeJumpPoints`를 더한다. 고친 값의 RunId는 **선택** 인자로 받는다. 없으면 지금과 똑같이 동작한다.
4. `/wafers.html` 표에 "점화 실패"와 "고친 깊이" 칸을 더한다. 고친 깊이는 실측이 아니라 **계산값**이라고 화면에 적는다. 값이 없으면 기존 화면처럼 표시한다.
5. .NET 시험과 파이썬 시험을 고치고 더한다.
6. `B03_WAFER_RESULTS.md`를 새 값에 맞게 고치고 `docs/reports/2027-01-01-e05-설비측-결과-화면-연결.md` 보고서를 쓴다.

## 하지 말 것

- **재기 판단 규칙을 바꾸지 않는다.** "점화 2회 이상 실패하면 재기"를 시험했더니 ±0.2 µm에서 5장을 더 재고 놓친 웨이퍼는 7장에서 6장이 됐다. 아무거나 더 재는 것과 차이가 없어 채택하지 않았다. 점화 실패는 참고 정보다.
- 튐의 원인(물결 차수 오류)과 점화 실패의 원인을 확정된 사실처럼 쓰지 않는다.
- PVD·LAM 9600 결과는 넣지 않는다. 최신 논문보다 낫지 않다.

## 끝났다고 보는 기준

- 재기로 표시되는 웨이퍼가 ±0.2/0.3/0.5 µm에서 그대로 61/49/26장이다.
- 점화 실패 0·1·2·3번 웨이퍼가 9·63·21·3장이다.
- 새 항목을 틀린 출처로 보내면 400으로 거부되고 저장은 0건이다.
- 빌드 경고가 늘지 않고, 관련 시험이 모두 통과한다. 돌리지 못한 시험은 보고서에 적는다.
