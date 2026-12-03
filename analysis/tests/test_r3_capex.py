"""R3-1 CAPEX·ROI 계산 함수를 작은 입력으로 확인한다 (시뮬레이션은 돌리지 않는다)."""
import math

import pytest

from experiments.r3_capex import (ASSUMPTIONS, EOK, PLANS, breakeven_margin, cap_for, config_name,
                                  fleet_cost_per_wafer, max_starts_table, npv, payback_month, price,
                                  simulate_plan)
from params import load_params

BASE = load_params()


def test_npv_discounts_monthly_at_annual_rate():
    assert npv([100.0], 0.10) == pytest.approx(100.0)
    # 12개월 뒤 110은 연 10%에서 지금 100
    assert npv([0.0] * 12 + [110.0], 0.10) == pytest.approx(100.0)


def test_payback_is_first_month_cumulative_stays_non_negative():
    assert payback_month([-100, 50, 50, 10]) == 2
    assert payback_month([-100, 150, -100, 60]) == 3       # 다시 음수가 되면 다시 센다
    assert payback_month([-100, 10]) is None
    assert payback_month([0.0, 0.0]) == 0


def _grid_row(starts, config, q=0.01, x=1.3):
    return {"starts": starts, "config": config, "qtime_violation_rate": q, "x_factor": x}


def test_max_starts_stops_at_first_violated_criterion():
    grid = [_grid_row(22, "현재"), _grid_row(23, "현재", x=1.65), _grid_row(24, "현재", q=0.09),
            _grid_row(22, "Photo+1"), _grid_row(23, "Photo+1"), _grid_row(24, "Photo+1", q=0.075)]
    caps = max_starts_table(grid, BASE)
    # 현재: 23로트는 Q-time·가동률 기준을 지키고 X-factor만 넘는다. 24로트는 Photo 가동률 93.5%로 기준 1 위반
    assert caps["현재"]["max_starts"] == 23
    assert caps["현재"]["max_starts_xfactor"] == 22
    # Photo+1: 24로트에서 Q-time 위반 7.5% > 5%
    assert caps["Photo+1"]["max_starts"] == 23
    # 시뮬레이션하지 않은 조합은 없음
    assert caps["Photo+1·Dep+1"]["max_starts"] is None


def test_cap_for_uses_best_simulated_subset():
    caps = {name: {"max_starts": s} for name, s in
            [("현재", 23), ("Photo+1", 23), ("Photo+1·Etch+1", 23), ("Photo+1·Dep+1", 25), ("Photo+1·Dep+1·Etch+1", 27)]}
    assert cap_for({}, caps) == 23
    assert cap_for({"Deposition": 1}, caps) == 23            # Photo 없이 Dep만: 늘지 않는다
    assert cap_for({"Photo": 1, "Deposition": 1}, caps) == 25
    assert cap_for({"Photo": 1, "Deposition": 1, "Etch": 1}, caps) == 27
    assert config_name({"Deposition": 1, "Photo": 1}) == "Photo+1·Dep+1"


def test_plan_cashflows_pay_deposit_and_balance_and_count_extra_wafers():
    caps = {name: {"max_starts": s} for name, s in
            [("현재", 23), ("Photo+1", 23), ("Photo+1·Etch+1", 23), ("Photo+1·Dep+1", 25), ("Photo+1·Dep+1·Etch+1", 27)]}
    a = ASSUMPTIONS
    none = simulate_plan("A", {}, caps, 1.5e6)
    assert all(cf == 0 for cf in none.cashflows) and none.npv_won == 0
    assert none.starts[0] == 22 and none.starts[-1] == 23

    r = simulate_plan("D", PLANS["D Photo+Dep+Etch (Dep·Etch 6개월 뒤 발주)"], caps, 0.0)
    # 공헌이익 0이면 현금흐름 합 = −투자비 − 운영비
    om_months = a["horizon_months"] - 12
    expected = -(price("Photo") + price("Deposition") + price("Etch")) * (1 + a["om_rate_per_year"] / 12 * om_months)
    assert sum(r.cashflows) == pytest.approx(expected)
    assert r.cashflows[0] == pytest.approx(-price("Photo") * a["deposit_share"])
    assert r.starts[11] == 23 and r.starts[12] == 27          # 모두 12개월 뒤 가동
    wpm = a["wafers_per_lot"] * 365 / 12
    assert r.extra_wafers[12] == pytest.approx(4 * wpm)


def test_breakeven_margin_gives_zero_npv():
    caps = {name: {"max_starts": s} for name, s in
            [("현재", 23), ("Photo+1", 23), ("Photo+1·Etch+1", 23), ("Photo+1·Dep+1", 25), ("Photo+1·Dep+1·Etch+1", 27)]}
    orders = PLANS["C Photo+Dep (Dep 6개월 뒤 발주)"]
    be = breakeven_margin(orders, caps)
    assert simulate_plan("C", orders, caps, be).npv_won == pytest.approx(0.0, abs=1.0)
    assert math.isinf(breakeven_margin(PLANS["B Photo만"], caps))   # 증산이 없으면 손익분기도 없다


def test_fleet_cost_per_wafer():
    c = fleet_cost_per_wafer(BASE, {}, 22)
    value = 2 * 50 + 4 * 100 + 4 * 650 + 5 * 100 + 2 * 50
    assert c["fleet_value_eok"] == pytest.approx(value)
    per = value * EOK * (1 / 5 + 0.08) / (22 * 25 * 365)
    assert c["cost_per_wafer_won"] == pytest.approx(per)
