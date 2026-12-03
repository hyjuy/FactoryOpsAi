"""R3-2 OEE 계산을 손으로 셀 수 있는 작은 입력으로 확인한다."""
import pandas as pd
import pytest

from experiments.r3_oee import (batch_fill_loss_h, classify_passes, group_oee, ideal_minutes, loss_tree,
                                oee_table)

# 그룹 2개짜리 작은 파라미터: 단일 설비 Photo(60분), 배치 설비 Clean(배치 120분, 최대 4로트)
P = {"groups": {"Photo": {"process_min": 60}, "Clean": {"process_min": 120, "batch": {"max_lots": 4, "min_lots": 1}}}}


def states(tool, group, **hours):
    return [{"tool_id": tool, "group": group, "state": s, "start_time": "", "end_time": "", "duration_h": h}
            for s, h in hours.items()]


def lot_rows(rows):
    cols = ["lot_id", "step", "group", "tool_id", "start_time", "batch_id"]
    return pd.DataFrame([dict(zip(cols, r)) for r in rows])


def test_ideal_minutes_batch_is_full_batch_share():
    assert ideal_minutes(P) == {"Photo": 60.0, "Clean": 30.0}


def test_rework_and_scrap_passes_are_bad():
    lots = lot_rows([
        ("L1", 4, "Photo", "P1", "2026-01-01T01:00", ""),
        ("L1", 4, "Photo", "P1", "2026-01-01T03:00", ""),    # 재작업: 같은 단계 두 번 → 첫 번째가 불량
        ("L2", 4, "Photo", "P1", "2026-01-01T05:00", ""),    # 폐기 로트 → 불량
        ("L3", 4, "Photo", "P1", "2026-01-01T07:00", ""),
    ])
    q = pd.DataFrame([{"lot_id": "L2", "result": "Scrap"}, {"lot_id": "L1", "result": "Rework"}])
    out = classify_passes(lots, q, P)
    good = out.set_index(["lot_id", "start_time"])["good"]
    assert not good[("L1", "2026-01-01T01:00")]
    assert good[("L1", "2026-01-01T03:00")]
    assert not good[("L2", "2026-01-01T05:00")]
    assert good[("L3", "2026-01-01T07:00")]
    assert out["reworked"].sum() == 1 and out["scrapped"].sum() == 1


def test_oee_factors_and_loss_tree_add_up():
    # Photo 1대, 달력 10h: PM 1h, 고장 1h, 대기 2h, 가공 6h. 가공 5로트 × 1h = 이론 5h, 그중 1로트 폐기
    st = pd.DataFrame(states("P1", "Photo", Productive=6.0, Standby=2.0, ScheduledDowntime=1.0,
                             UnscheduledDowntime=1.0))
    lots = lot_rows([(f"L{i}", 3, "Photo", "P1", f"t{i}", "") for i in range(5)])
    q = pd.DataFrame([{"lot_id": "L0", "result": "Scrap"}])
    t = oee_table(st, classify_passes(lots, q, P), P).iloc[0]
    assert t["availability"] == pytest.approx(0.8)            # (6 + 2) / 10
    assert t["operational_eff"] == pytest.approx(0.75)        # 6 / 8
    assert t["rate_eff"] == pytest.approx(5 / 6)              # 5 / 6
    assert t["performance"] == pytest.approx(5 / 8)
    assert t["quality"] == pytest.approx(0.8)                 # 4 / 5
    assert t["oee"] == pytest.approx(0.4)                     # 4 / 10
    assert t["oee"] == pytest.approx(t["availability"] * t["performance"] * t["quality"])
    tree = loss_tree(t)
    assert sum(tree.values()) == pytest.approx(10.0)
    assert tree["속도: 짧은 정지·변동"] == pytest.approx(1.0) and tree["품질: 폐기"] == pytest.approx(1.0)


def test_batch_fill_loss_counts_empty_slots():
    # 배치 2개: 4로트(꽉 참), 2로트(절반) → 손실 = 120분 × 0.5 = 1h
    lots = lot_rows([(f"A{i}", 1, "Clean", "C1", "t1", "B1") for i in range(4)]
                    + [(f"B{i}", 1, "Clean", "C1", "t2", "B2") for i in range(2)])
    passes = classify_passes(lots, None, P)
    assert batch_fill_loss_h(passes, P)["C1"] == pytest.approx(1.0)
    # 가공 4.2h → 이론 6로트 × 0.5h = 3h, 배치 손실 1h, 나머지 0.2h는 짧은 정지·변동
    st = pd.DataFrame(states("C1", "Clean", Productive=4.2, Standby=5.8))
    t = oee_table(st, passes, P).iloc[0]
    assert t["speed_batch_h"] == pytest.approx(1.0)
    assert t["speed_minor_var_h"] == pytest.approx(0.2)


def test_group_oee_is_time_weighted_and_downtime_split_matches_e10():
    st = pd.DataFrame(states("P1", "Photo", Productive=8.0, Standby=0.0, UnscheduledDowntime=2.0)
                      + states("P2", "Photo", Productive=2.0, Standby=8.0))
    lots = lot_rows([(f"L{i}", 3, "Photo", "P1", f"t{i}", "") for i in range(8)]
                    + [(f"M{i}", 3, "Photo", "P2", f"t{i}", "") for i in range(2)])
    maint = pd.DataFrame([
        {"tool_id": "P1", "kind": "Failure", "cause": "Vacuum", "pm_name": None, "duration_h": 1.5},
        {"tool_id": "P1", "kind": "Failure", "cause": "Software", "pm_name": None, "duration_h": 0.5},
    ])
    t = oee_table(st, classify_passes(lots, None, P), P, maint)
    p1 = t.set_index("tool_id").loc["P1"]
    assert p1["fail_Vacuum"] == pytest.approx(1.5) and p1["fail_Software"] == pytest.approx(0.5)
    g = group_oee(t).iloc[0]
    assert g["oee"] == pytest.approx(10 / 20)      # 양품 이론 10h ÷ 달력 20h (설비 OEE 평균 (0.8 + 0.2)/2 와 같음)
    assert g["availability"] == pytest.approx(18 / 20)
