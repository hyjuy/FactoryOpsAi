"""A01 수지: 재공 카운터와 로트 기록이 하루마다 맞고, 재작업은 투입으로 세지 않는다."""
from experiments.a01_baseline import daily_balance, period_summary
from params import load_params
from sim import SimConfig, simulate

BASE = load_params()
SHORT = dict(warmup_h=5 * 24, run_h=20 * 24)
HEAVY = {"defect_rate_per_layer": 0.3}


def test_daily_balance_closes_and_matches_summarize():
    cfg = SimConfig(seed=2, quality=True, quality_overrides=HEAVY, **SHORT)
    rows, fab = daily_balance(BASE, cfg)
    s = period_summary(rows, fab)
    assert all(r["diff"] == 0 for r in rows) and s["diff"] == 0
    assert (s["completed"], s["scrapped"]) == (s["summarize_completed"], s["summarize_scrapped"])
    assert s["scrapped"] > 0 and s["reworks"] > 0
    assert len({l.id for l in fab.lots}) == len(fab.lots)          # 재작업해도 같은 로트
    assert abs(s["released"] - 22 * 20) <= 1                       # 재작업 수만큼 늘지 않는다
    for a, b in zip(rows, rows[1:]):
        assert a["wip_end"] == b["wip_start"]


def test_stepping_by_day_does_not_change_result():
    cfg = SimConfig(seed=4, quality=True, **SHORT)
    rows, fab = daily_balance(BASE, cfg)
    plain, _ = simulate(BASE, cfg)
    s = period_summary(rows, fab)
    assert (s["completed"], s["scrapped"]) == (plain.lots_completed, plain.lots_scrapped)
    assert s["cycle_time_h"] == plain.cycle_time_h and s["mean_wip"] == plain.wip
