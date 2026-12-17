"""공동 인계 1 예시: 중복 1건, 시간 순서, TrackIn/Out과 Down/Up의 짝."""
from collections import Counter

from experiments.handoff1_events import FIELDS, build
from params import load_params
from sim import FAILURE, FAILURE_CAUSES


def test_events_are_ordered_paired_and_have_one_duplicate():
    rows = build(load_params())
    assert rows == build(load_params())                                  # 재현
    assert rows[-1] in rows[:-1]
    unique = rows[:-1]
    assert len({(r["run_id"], r["event_id"]) for r in unique}) == len(unique)
    for run in ("normal", "failure", "alarm_hold"):
        part = [r for r in unique if r["run_id"] == run]
        assert [r["occurred_at"] for r in part] == sorted(r["occurred_at"] for r in part)
        kinds = Counter(r["event_type"] for r in part)
        assert kinds["TrackIn"] == kinds["TrackOut"] > 0
        assert kinds["EquipmentDown"] == kinds["EquipmentUp"]
    for r in rows:                                                       # B 합의: Down에만 보전 구분과 원인
        if r["event_type"] == "EquipmentDown":
            assert r["maintenance_kind"] == FAILURE and r["cause"] in FAILURE_CAUSES
        else:
            assert r["maintenance_kind"] == r["cause"] == ""
    assert all(list(r) == FIELDS and r["occurred_at"].endswith("Z") for r in rows)
