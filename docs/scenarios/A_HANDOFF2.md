# 공동 인계 2 · A 몫: 대조 기준값

담당 Claude A · 2026-12-17 · **이벤트 대조는 [B04](B04_EVENTS.md)에서 끝났고, 보류는 B05 대기 중이다** · 합성 데이터

## 1. A가 준비한 것

14일 시나리오([A07](A07_REPLAY.md), `run_id=sim-s1-d14`)를 API에 보낸 뒤 아래 값과 맞으면 된다.

| 항목 | 기대값 |
|---|---:|
| 이벤트 (`LotScrapped` 6건 포함) | 9612 |
| 투입 / 정상 완료 / 폐기 / 기말 재공 (로트) | 309 / 279 / 6 / 24 |
| 고장 / PM 정지시간 합 (h) | 214.85 / 487.08 |
| 설비별 정지 횟수·시간 | [`downtime_by_equipment.csv`](../../analysis/output/a07/downtime_by_equipment.csv) (17대) |

`events.csv`는 `python analysis/experiments/a07_replay.py`로 다시 만든다. 보류·해제는 [공동 인계 1](A_HANDOFF1.md)의 `alarm_hold`(보류 1, 해제 1, 남은 보류 0)를 쓴다.

## 2. 확인할 것

- 폐기는 `LotScrapped` 이벤트로 알린다(총괄 결정, 사용자 확인 전). API에서 읽은 재공이 24로 맞았다.
- 출하 이벤트는 없다. 출하량은 미검증이다.
- 보류 중 출하 0건 확인은 B05의 규칙(D3)이 정해진 뒤에 한다.
