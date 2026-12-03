"""Capacity 계산과 Operating Curve 근사식을 손계산과 비교한다."""
import math

import pytest

from capacity import bottleneck, capacity_table, first_expansions, required_tools, utilization
from opcurve import (departure_scv, effective_scv, estimate, kingman_ggm, raw_process_time,
                     with_starts, with_tools)
from params import load_params

P = load_params()


# ---- Capacity (docs/FAB_MODEL.md 6장 손계산) ----

def test_photo_utilization_hand_calc():
    # 22 × 3 × 65 = 4,290분 / (4 × 1,440 × 0.8690) = 85.7%
    assert utilization(P, "Photo", 22) == pytest.approx(4290 / (4 * 1440 * 0.86897), rel=1e-4)


def test_clean_utilization_depends_on_batch_size():
    assert utilization(P, "Clean", 22) == pytest.approx(0.578, abs=5e-4)
    assert utilization(P, "Clean", 22, batch_lots=3) == pytest.approx(0.771, abs=5e-4)


def test_photo_is_bottleneck_at_base_starts():
    assert bottleneck(P).group == "Photo"


def test_current_tools_meet_90_percent_limit_at_base():
    for c in capacity_table(P):
        assert c.required_tools <= c.tools, c.group


def test_required_tools_hand_calc():
    # 24로트: 24 × 195 = 4,680분 / (1,440 × 0.8690 × 0.9 = 1,126.2) = 4.16 → 5대
    assert required_tools(P, "Photo", 24) == 5
    # 23로트: 4,485 / 1,126.2 = 3.98 → 4대
    assert required_tools(P, "Photo", 23) == 4


def test_saturation_order():
    tbl = {c.group: c for c in capacity_table(P)}
    assert tbl["Photo"].saturation_starts == pytest.approx(25.67, abs=0.01)
    assert tbl["Photo"].limit_starts == pytest.approx(23.10, abs=0.01)
    assert tbl["Photo"].limit_starts < tbl["Deposition"].limit_starts < tbl["Etch"].limit_starts


def test_first_expansions():
    assert first_expansions(P, list(range(22, 27))) == [
        (24, "Photo", 1), (25, "Deposition", 1), (26, "Etch", 1)]


# ---- 대기행렬 근사식 ----

def test_kingman_reduces_to_mm1():
    # M/M/1: Wq = u/(1-u) · te → u=0.5, te=10 → 10
    assert kingman_ggm(1.0, 1.0, 0.5, 1, 10.0) == pytest.approx(10.0)


def test_kingman_close_to_exact_mm2():
    # M/M/2, u=0.8: Erlang C = 2u²/(1+u) = 0.7111, Wq = C·te/(m(1-u)) = 17.78
    exact = (2 * 0.8**2 / 1.8) * 10.0 / (2 * 0.2)
    assert kingman_ggm(1.0, 1.0, 0.8, 2, 10.0) == pytest.approx(exact, rel=0.03)


def test_kingman_infinite_when_saturated():
    assert math.isinf(kingman_ggm(1.0, 1.0, 1.0, 3, 10.0))


def test_departure_scv_limits():
    assert departure_scv(1.0, 1.0, 0.7, 1) == pytest.approx(1.0)   # M/M/1 출발은 포아송
    assert departure_scv(0.3, 2.0, 0.0, 2) == pytest.approx(0.3)   # 빈 설비는 도착 변동을 그대로 넘긴다


def test_photo_effective_scv_hand_calc():
    # 고장: 2 × 0.93458 × 0.06542 × 705.6/65 = 1.3274
    # PM 주간/월간/분기: 0.2334 + 0.2223 + 0.2952, 가공 변동 0.0289² = 0.0008 → 합 2.079
    assert effective_scv(P["groups"]["Photo"], P["process_time_cv"] ** 2) == pytest.approx(2.079, abs=2e-3)


def test_raw_process_time():
    assert raw_process_time(P) == 930  # 3 × (90 + 60 + 65 + 75 + 20)


def test_estimate_utilization_matches_capacity():
    e = estimate(P)
    for c in capacity_table(P):
        assert e.groups[c.group].utilization == pytest.approx(c.utilization, rel=1e-9)


def test_cycle_time_grows_with_load_and_falls_with_tools():
    ct = [estimate(with_starts(P, s)).cycle_time_min for s in (18, 20, 22, 24)]
    assert ct == sorted(ct)
    assert estimate(with_tools(P, {"Photo": 5})).cycle_time_min < estimate(P).cycle_time_min
    assert estimate(P).x_factor > 1.0
