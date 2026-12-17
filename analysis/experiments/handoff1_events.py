"""공동 인계 1: 가상 이벤트 교환 형식의 작은 예시 파일을 만든다. B 검토용 초안.

실행 (저장소 루트에서): python analysis/experiments/handoff1_events.py
결과: analysis/output/handoff1/events.csv

- normal, failure: 시뮬레이션(quality 조건, 시드 1)의 로트·정비 기록에서 뽑는다
- alarm_hold: 시뮬레이터에 알람·보류가 없어 손으로 만든 사례다. D3 결정이 아니다
- recipe_id는 모델에 없어 'R-<공정>-L<층>'으로 만든다
"""
from __future__ import annotations

import csv
import sys
from datetime import timedelta
from pathlib import Path

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from params import load_params  # noqa: E402
from sim import FAILURE, SimConfig, lot_id, simulate  # noqa: E402

OUT = ANALYSIS / "output" / "handoff1"
FIELDS = ["run_id", "event_id", "occurred_at", "equipment_code", "event_type", "lot_id", "recipe_id",
          "maintenance_kind", "cause"]     # 뒤의 둘은 EquipmentDown에서만 채운다 (B_HANDOFF1.md 3번)


def build(params: dict) -> list[dict]:
    """사례별 run_id가 다른 이벤트 목록. 마지막 줄은 중복 재전송 시험용 사본이다."""
    cfg = SimConfig(seed=1, run_h=30 * 24, quality=True, log_lots=True, log_maintenance=True)
    _, fab = simulate(params, cfg)
    w0 = cfg.warmup_min
    layers = params["route"]["steps_per_layer"]

    def iso(minutes: float) -> str:
        return (cfg.start_time + timedelta(minutes=minutes)).isoformat(timespec="seconds") + "Z"

    def recipe(group: str, step: int) -> str:
        return f"R-{group.upper()}-L{step // len(layers) + 1}"

    def emit(run: str, items: list[tuple]) -> list[dict]:
        items = sorted(items, key=lambda x: x[0])      # 안정 정렬: 같은 시각은 넣은 순서
        # 항목: (시각, 설비, 종류, 로트, 레시피[, 보전 구분, 원인])
        return [dict(zip(FIELDS, (run, f"{run}-{i:03d}", iso(t), tool.upper(), kind, lot, rec, *(extra or ("", "")))))
                for i, (t, tool, kind, lot, rec, *extra) in enumerate(items, 1)]

    def track(lot, step, group, tool, start, end) -> list[tuple]:
        return [(start, tool, "TrackIn", lot_id(lot), recipe(group, step)),
                (end, tool, "TrackOut", lot_id(lot), recipe(group, step))]

    # 1) 정상 완료: 재작업 없이 끝난 첫 로트
    normal = next(l for l in fab.lots if l.release >= w0 and l.finish and not l.scrapped and not l.reworks)
    steps = [r for r in fab.lot_log if r[0] is normal]
    items = [(normal.release, "", "LotReleased", lot_id(normal), "")]
    for lot, step, group, tool, _, start, end, _ in steps:
        items += track(lot, step, group, tool, start, end)
    items.append((normal.finish, "", "LotCompleted", lot_id(normal), ""))
    out = emit("normal", items)

    # 2) 고장 복구: 로트 가공 중에 시작한 첫 고장 (배치가 아닌 설비)
    for tool, _, kind, cause, _, t0, t1 in sorted(fab.maintenance_log, key=lambda r: r[5]):
        hit = [r for r in fab.lot_log if r[3] == tool and r[5] < t0 < r[6] and not r[7]]
        if kind == FAILURE and t0 >= w0 and hit:
            lot, step, group, _, _, start, end, _ = hit[0]
            break
    else:
        raise RuntimeError("가공 중 고장 사례가 없다")
    items = track(lot, step, group, tool, start, end)
    items += [(t0, tool, "EquipmentDown", "", "", FAILURE, cause), (t1, tool, "EquipmentUp", "", "")]
    out += emit("failure", items)

    # 3) 알람 후 보류 (합성): 식각 알람 → 로트 보류 → 승인 해제 → 계측
    t, lot, rec = w0, "LDEMO1", "R-ETCH-L1"
    out += emit("alarm_hold", [
        (t, "Etch-01", "TrackIn", lot, rec), (t + 30, "Etch-01", "Alarm", lot, rec),
        (t + 75, "Etch-01", "TrackOut", lot, rec), (t + 75, "Etch-01", "LotHold", lot, rec),
        (t + 195, "", "HoldReleased", lot, ""),
        (t + 200, "Metrology-01", "TrackIn", lot, "R-METROLOGY-L1"),
        (t + 220, "Metrology-01", "TrackOut", lot, "R-METROLOGY-L1")])

    return out + [dict(out[-1])]


def main() -> None:
    rows = build(load_params())
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "events.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(len(rows), "rows,", len({(r["run_id"], r["event_id"]) for r in rows}), "unique")


if __name__ == "__main__":
    main()
