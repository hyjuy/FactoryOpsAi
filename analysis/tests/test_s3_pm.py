"""시나리오 3 (E10 상태, MTBF·MTTR, 정지 파레토, PM 일정) 계산 함수를 작은 합성 로그로 확인한다."""
import pandas as pd
import pytest

from experiments.s3_pm import (concurrency, downtime_pareto, e10_table, improve, mtbf_mttr, offsets_for_sim, optimize_offsets,
                               overlap_hours, pm_first_times, pm_intervals)

T0 = pd.Timestamp("2026-01-01")


def ts(h):
    return T0 + pd.Timedelta(hours=h)


def states():
    # 설비 1대, 100시간: 가공 50, 대기 30, PM 10, 고장 10
    spans = [("Productive", 0, 50), ("Standby", 50, 80), ("ScheduledDowntime", 80, 90), ("UnscheduledDowntime", 90, 100)]
    return pd.DataFrame([{"tool_id": "Photo-01", "group": "Photo", "state": s, "start_time": ts(a), "end_time": ts(b),
                          "duration_h": b - a} for s, a, b in spans])


def maint():
    rows = [("Failure", "Software", "", 90, 95), ("Failure", "Transfer", "", 95, 100), ("PreventiveMaintenance", "", "weekly", 80, 90),
            ("Failure", "Software", "", 200, 201)]   # 측정 구간 밖
    return pd.DataFrame([{"tool_id": "Photo-01", "group": "Photo", "kind": k, "cause": c, "pm_name": n,
                          "start_time": ts(a), "end_time": ts(b), "duration_h": b - a} for k, c, n, a, b in rows])


def test_e10_table_fractions_availability_utilization():
    t = e10_table(states(), ts(0), ts(100)).loc["Photo"]
    assert t["total_h"] == pytest.approx(100)
    assert t["Productive_frac"] == pytest.approx(0.5)
    assert t["availability"] == pytest.approx(0.8)
    assert t["utilization"] == pytest.approx(50 / 80)
    # 구간을 자르면 겹친 시간만 센다
    assert e10_table(states(), ts(40), ts(60)).loc["Photo", "Productive"] == pytest.approx(10)


def test_mtbf_mttr_from_logs():
    m = mtbf_mttr(maint(), states(), ts(0), ts(100)).loc["Photo"]
    assert m["failures"] == 2
    assert m["mttr_h"] == pytest.approx(5.0)
    assert m["mtbf_h"] == pytest.approx(80 / 2)          # 가동 가능 시간 80h ÷ 고장 2번


def test_downtime_pareto_sorted_with_cumulative_share():
    p = downtime_pareto(maint(), ts(0), ts(100))
    assert p["category"].iloc[0] == "PM: weekly"
    assert set(p["category"]) == {"PM: weekly", "고장: Software", "고장: Transfer"}
    assert p["hours"].sum() == pytest.approx(20)
    assert p["cum_share"].iloc[-1] == pytest.approx(1.0)
    assert list(p["hours"]) == sorted(p["hours"], reverse=True)


PARAMS = {"groups": {"Photo": {"tools": 2, "pm": [{"name": "weekly", "interval_h": 100, "duration_h": 10},
                                                   {"name": "monthly", "interval_h": 400, "duration_h": 20}]}}}


def test_pm_first_times_follow_sim_rule():
    f = pm_first_times(PARAMS, "Photo")
    assert f[("Photo-01", "weekly")] == pytest.approx(25)     # 100 × 0.5 / 2
    assert f[("Photo-02", "weekly")] == pytest.approx(75)     # 100 × 1.5 / 2
    g = pm_first_times(PARAMS, "Photo", stagger=False)
    assert g[("Photo-01", "weekly")] == g[("Photo-02", "weekly")] == pytest.approx(50)
    h = pm_first_times(PARAMS, "Photo", offsets_h={"Photo-01:weekly": 3, "Photo-02": 7})
    assert h[("Photo-01", "weekly")] == 3 and h[("Photo-02", "monthly")] == 7
    assert offsets_for_sim(h)["Photo-01:weekly"] == 3


def test_same_tool_pms_run_one_after_another():
    first = {("Photo-01", "weekly"): 0.0, ("Photo-01", "monthly"): 5.0}
    iv = pm_intervals(PARAMS, "Photo", first, horizon_h=50)
    assert sorted((s, e) for _, s, e in iv) == [(0.0, 10.0), (10.0, 30.0)]   # 월간은 주간 PM이 끝난 뒤


def test_concurrency_and_overlap():
    iv = [("A", 0, 10), ("B", 5, 15), ("C", 8, 9)]
    c = concurrency(iv, 0, 20)
    assert c[0] == pytest.approx(5) and c[1] == pytest.approx(10) and c[2] == pytest.approx(4) and c[3] == pytest.approx(1)
    assert sum(c.values()) == pytest.approx(20)
    assert overlap_hours(iv, 0, 20) == pytest.approx(5)


def test_optimizer_removes_overlap_of_unstaggered_schedule():
    start = pm_first_times(PARAMS, "Photo", stagger=False)
    before = overlap_hours(pm_intervals(PARAMS, "Photo", start, 800), 0, 800)
    assert before > 0
    best = optimize_offsets(PARAMS, "Photo", 0, 800, step_h=5, start=start)
    assert overlap_hours(pm_intervals(PARAMS, "Photo", best, 800), 0, 800) == pytest.approx(0)


def test_improve_scales_only_target():
    p = {"groups": {"Photo": {"mttr_h": 12.0, "pm": [{"name": "weekly", "interval_h": 168, "duration_h": 8.0},
                                                       {"name": "monthly", "interval_h": 720, "duration_h": 16.0}]}}}
    a = improve(p, "Photo", "mttr_h", 0.75)
    assert a["groups"]["Photo"]["mttr_h"] == pytest.approx(9.0)
    b = improve(p, "Photo", "duration_h", 0.75, "weekly")
    assert [pm["duration_h"] for pm in b["groups"]["Photo"]["pm"]] == [pytest.approx(6.0), 16.0]
    assert p["groups"]["Photo"]["mttr_h"] == 12.0 and p["groups"]["Photo"]["pm"][0]["duration_h"] == 8.0
