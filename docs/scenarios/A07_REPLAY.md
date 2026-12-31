# A07 · 이벤트 재생과 일일 보고

담당 Claude A · 2026-12-17 · **합성 데이터, 사람 검토 전** · API 전송은 [B04](B04_EVENTS.md)에서 추가

## 1. 사용

```
python analysis/experiments/a07_replay.py [--speed 86400] [--limit 500] [--api] [--batch 1000]
```

14일 시나리오(시드 1, 예열 없음, quality)를 이벤트로 바꿔 시간 순서대로 `analysis/output/a07/store.jsonl`에 저장하고, 저장된 이벤트로 `daily_report.csv`를 만든다. `--limit`으로 멈춘 뒤 다시 실행하면 저장된 것은 중복으로 세고 이어서 저장한다. 처음부터 다시 하려면 `store.jsonl`을 지운다. 코드나 설정이 바뀌어 같은 키의 내용이 달라지면 거부한다. 폐기 이벤트를 더하면서 번호가 바뀌었으므로 예전 `store.jsonl`은 지운다. `--api`는 파일 대신 FactoryOps API에 저장하고, 없는 설비는 먼저 등록한다.

## 2. 확인한 것

| 항목 | 결과 |
|---|---|
| 14일 이벤트 | 9,612건 (폐기 이벤트 6건 포함). 다시 실행하면 저장 0, 중복 9,612 |
| 100건에서 정지 후 재개 | 일일 보고가 한 번에 재생한 것과 같음 |
| 투입·완료·폐기·기말 재공·고장 정지시간 | 시뮬레이션 기록과 일치 |
| 보류 사례 (공동 인계 1의 `alarm_hold`) | 보류 1, 해제 1, 남은 보류 0, 중복 1건은 한 번만 |
| 같은 키, 다른 내용 | 요청 전체 거부 |

위 항목은 `analysis/tests/test_a07_replay.py`가 확인한다 (14일 건수는 실행 출력).

## 3. 보고 항목과 한계

`released, completed, scrapped, wip_end, on_time, late, holds, hold_releases, held_end, failure_down_h, pm_down_h` (UTC 날짜별).

- 폐기는 `LotScrapped` 이벤트로 센다(B04, 총괄 결정·사용자 확인 전). 납기는 이벤트에 없어 보조 표 `lots.csv`에서 읽는다.
- "설비 손실"은 정지시간까지다. 생산 손실량 환산은 하지 않는다.
- 진행 중인 정지와 가공은 내보내지 않는다.
- 시뮬레이션 시나리오에는 보류가 없다. 보류 조건은 D3 결정 전이다.
- 모니터링 화면([B07](B07_MONITOR.md))의 계산과 이 보고의 합계는 `analysis/tests/test_b07_monitor.py`가 비교한다.
