"""A06: 판정 조건과 현금흐름 계산 (시뮬레이션은 다시 돌리지 않는다)."""
from experiments import a06_capacity as a06

CAPS = {c: {"cap": 29 if c.endswith("E") else 23, "yield": 0.984, "need_load": 28 if c.endswith("E") else 0}
        for c in a06.COMBOS}


def test_reasons_lists_each_broken_criterion():
    ok = {"max_util": 0.9, "qtime_violation_rate": 0.05, "wip_slope": 0.05}
    assert a06.reasons(ok) == []
    assert a06.reasons({"max_util": 0.91, "qtime_violation_rate": 0.06, "wip_slope": 0.1}) == \
        ["가동률", "Q-time", "재공 증가"]


def test_no_change_has_no_cash_and_investment_pays_on_order_and_arrival():
    assert set(a06.cashflows("---", CAPS)) == {0.0}
    assert set(a06.cashflows("OP-", CAPS)) == {0.0}                     # 최대 투입량이 같으면 증분도 없다
    cf = a06.cashflows("--E", CAPS)
    assert cf[0] == -0.3 * 650e8 and cf[6] == -0.3 * 200e8              # Photo는 0개월, 나머지는 6개월에 계약금
    assert cf[11] == 0 and cf[13] > 0                                   # 12개월에 가동
    assert a06.cashflows("--E", CAPS, delay_m=6)[13] == 0


def test_lower_demand_lowers_value():
    full, low = a06.cashflows("--E", CAPS), a06.cashflows("--E", CAPS, demand_good=24)
    assert sum(low) < sum(full)
