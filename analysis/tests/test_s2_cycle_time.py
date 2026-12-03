"""시나리오 2 사이클 타임 분해 함수를 손으로 답을 아는 작은 로그로 확인한다."""
import math

import pandas as pd
import pytest

from experiments.s2_cycle_time import (COMPONENTS, batch_forming_wait, concentration, decompose_steps, group_table, littles_law_by_group,
                                       lot_cycle_times, step_table, time_average_count, to_hours, window_lots,
                                       x_factor)

# 그룹 2개짜리 작은 경로: Clean(배치, 90분) → Photo(65분). 변동 없음
PARAMS = {"process_time_cv": 0.0,
          "groups": {"Clean": {"process_min": 90, "batch": {"max_lots": 4, "min_lots": 2}},
                     "Photo": {"process_min": 65}}}


def rows():
    # 로트 A: 0h 도착, 로트 B: 1h 도착 → 둘이 배치(1h에 시작, 2.5h에 끝)
    #   A는 배치 대기 1h, 설비 대기 0. B는 대기 0
    # Photo: A는 2.5h 도착, 바로 시작, 가공 중 고장으로 65분 + 1h (끝 4.5833h)
    #        B는 2.5h 도착, A가 끝난 4.5833h에 시작 → 설비 대기 2.0833h, 가공 65분
    h = 65 / 60
    return pd.DataFrame([
        {"lot_id": "A", "step": 1, "group": "Clean", "release_time": 0.0, "arrive_time": 0.0, "start_time": 1.0,
         "end_time": 2.5, "batch_id": "B1"},
        {"lot_id": "B", "step": 1, "group": "Clean", "release_time": 1.0, "arrive_time": 1.0, "start_time": 1.0,
         "end_time": 2.5, "batch_id": "B1"},
        {"lot_id": "A", "step": 2, "group": "Photo", "release_time": 0.0, "arrive_time": 2.5, "start_time": 2.5,
         "end_time": 2.5 + h + 1.0, "batch_id": pd.NA},
        {"lot_id": "B", "step": 2, "group": "Photo", "release_time": 1.0, "arrive_time": 2.5,
         "start_time": 2.5 + h + 1.0, "end_time": 2.5 + 2 * h + 1.0, "batch_id": pd.NA},
    ]).astype({"batch_id": "string"})


def test_decompose_splits_process_down_batch_and_queue():
    s = decompose_steps(rows(), PARAMS).set_index(["lot_id", "step"])
    h = 65 / 60
    assert s.loc[("A", 1), "batch_forming"] == pytest.approx(1.0)
    assert s.loc[("A", 1), "queue"] == pytest.approx(0.0)
    assert s.loc[("B", 1), "batch_forming"] == pytest.approx(0.0)
    assert s.loc[("A", 1), "process"] == pytest.approx(1.5)
    assert s.loc[("A", 2), "in_process_down"] == pytest.approx(1.0)
    assert s.loc[("A", 2), "process"] == pytest.approx(h)
    assert s.loc[("B", 2), "queue"] == pytest.approx(h + 1.0)
    assert s.loc[("B", 2), "batch_forming"] == pytest.approx(0.0)


def test_lot_components_add_up_to_cycle_time():
    lots = lot_cycle_times(decompose_steps(rows(), PARAMS), n_steps=2)
    assert list(lots.index) == ["A", "B"]
    assert lots["unexplained"].abs().max() == pytest.approx(0.0, abs=1e-9)
    assert lots.loc["A", "cycle_time"] == pytest.approx(2.5 + 65 / 60 + 1.0)
    rpt = (90 + 65) / 60
    assert x_factor(lots, rpt) == pytest.approx(lots["cycle_time"].mean() / rpt)
    # 끝나지 않은 로트(단계 수 부족)는 빠진다
    assert len(lot_cycle_times(decompose_steps(rows().iloc[:3], PARAMS), n_steps=2)) == 1
    assert len(window_lots(lots, 0.5, 100)) == 1      # A는 0h 투입이라 구간 밖


def test_step_and_group_tables():
    s = decompose_steps(rows(), PARAMS)
    st = step_table(s)
    assert list(st["step"]) == [1, 2]
    assert st.loc[st["step"] == 2, "wait"].iloc[0] == pytest.approx((65 / 60 + 1.0) / 2)
    g = group_table(s)
    assert g.index[0] == "Photo"                       # 로트당 대기가 가장 긴 그룹이 먼저
    assert g.loc["Photo", "visits_per_lot"] == 1
    c = concentration(g)
    assert c["share"].sum() == pytest.approx(1.0)


def test_time_average_count_and_littles_law():
    # 구간 [0,10]에 길이 2인 대기 5개 → 시간 평균 1개
    import numpy as np

    starts = np.arange(0, 10, 2.0)
    assert time_average_count(starts, starts + 2.0, 0.0, 10.0) == pytest.approx(1.0)
    # 대기 구간이 일정한 흐름: 1h마다 도착, 각자 0.5h 대기 후 1h 가공 → L = λW
    n = 200
    df = pd.DataFrame({"group": "Photo", "arrive_time": np.arange(n, dtype=float),
                       "start_time": np.arange(n) + 0.5, "end_time": np.arange(n) + 1.5})
    ll = littles_law_by_group(df, 10.0, 150.0).set_index("kind")
    assert ll.loc["queue", "L_time_avg"] == pytest.approx(0.5)
    assert ll.loc["queue", "lambda_x_W"] == pytest.approx(0.5)
    assert ll.loc["system", "L_time_avg"] == pytest.approx(1.5)
    assert abs(ll.loc["system", "rel_error"]) < 1e-9


def test_to_hours_converts_iso_times():
    df = pd.DataFrame({"release_time": pd.to_datetime(["2026-01-01T00:00:00", "2026-01-01T06:00:00"]),
                       "arrive_time": pd.to_datetime(["2026-01-01T01:30:00", "2026-01-02T00:00:00"])})
    out = to_hours(df, pd.Timestamp("2026-01-01"))
    assert list(out["release_time"]) == [0.0, 6.0]
    assert list(out["arrive_time"]) == [1.5, 24.0]
    assert set(COMPONENTS) == {"process", "in_process_down", "batch_forming", "queue"}
    assert not math.isnan(out["arrive_time"].sum())


def test_batch_forming_excludes_waiting_for_busy_tool():
    import numpy as np

    # 최소 배치 2. 0h·1h에 두 로트 도착 → 1h부터 시작 가능하지만 설비가 바빠 3h에 시작
    # 첫 로트: 0~1h는 배치 대기(로트 1개), 1~3h는 설비 대기
    bf = batch_forming_wait(np.array([0.0, 1.0]), np.array([3.0, 3.0]), 2)
    assert bf == pytest.approx([1.0, 0.0])
    # 세 번째 로트가 4h에 혼자 와서 6h에 다음 로트와 함께 시작 → 2h 모두 배치 대기
    bf = batch_forming_wait(np.array([0.0, 1.0, 4.0, 6.0]), np.array([3.0, 3.0, 6.0, 6.0]), 2)
    assert bf == pytest.approx([1.0, 0.0, 2.0, 0.0])
