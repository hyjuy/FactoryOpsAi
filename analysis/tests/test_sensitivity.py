"""민감도 분석과 시나리오 1 시뮬레이션 실험의 계산 함수를 작은 입력으로 확인한다 (긴 실험은 돌리지 않는다)."""
import math

import pytest

from experiments.s1_capacity_sim import hand_utilization, is_stable, paired_diff, run_one, summarize, variant
from experiments.sensitivity import (FACTORS, crossover, expansion_order, order_holds, photo_limit_starts,
                                     scale_groups, scenarios, set_clean_min_batch, tornado_rows)
from params import load_params

BASE = load_params()


def test_variant_adds_tools_and_starts_without_touching_original():
    p = variant(BASE, starts=24, add={"Photo": 1})
    assert p["groups"]["Photo"]["tools"] == BASE["groups"]["Photo"]["tools"] + 1
    assert p["release"]["lots_per_day"] == 24
    assert BASE["release"]["lots_per_day"] == 22
    assert BASE["groups"]["Photo"]["tools"] == 4


def test_stability_follows_hand_utilization():
    # Photo 4대: 24로트 93.5%(안정), 25로트 97.3%(불안정). Photo 5대면 25로트도 안정
    assert hand_utilization(variant(BASE, 24))["Photo"] == pytest.approx(0.935, abs=0.001)
    assert is_stable(variant(BASE, 24))
    assert not is_stable(variant(BASE, 25))
    assert is_stable(variant(BASE, 25, {"Photo": 1}))


def test_paired_diff_uses_per_seed_differences():
    # 짝지은 차이가 모두 2라면 평균 2, 반폭 0 (각 값의 산포가 커도)
    m, h = paired_diff([10.0, 30.0, 50.0], [8.0, 28.0, 48.0])
    assert m == pytest.approx(2.0)
    assert h == pytest.approx(0.0)
    with pytest.raises(ValueError):
        paired_diff([1.0], [1.0, 2.0])


def test_summarize_groups_by_keys():
    rows = [{"a": 1, "x": 1.0}, {"a": 1, "x": 3.0}, {"a": 2, "x": 5.0}, {"a": 2, "x": 5.0}]
    s = summarize(rows, ("a",), ["x"])
    assert [r["a"] for r in s] == [1, 2]
    assert s[0]["x"] == pytest.approx(2.0) and s[0]["reps"] == 2
    assert s[1]["x_ci95"] == pytest.approx(0.0)


def test_run_one_short_run_returns_metrics():
    job = {"params": variant(BASE, 22), "seed": 1, "warmup_h": 24, "run_h": 5 * 24, "config": "현재"}
    r = run_one(job)
    assert r["config"] == "현재" and "params" not in r
    assert r["cycle_time_h"] >= 15.5 - 1.0          # 순수 가공 시간(±5% 변동) 아래로 갈 수 없다
    assert r["x_factor"] == pytest.approx(r["cycle_time_h"] / 15.5)
    assert 0 < r["util_Photo"] < 1


def test_base_expansion_order_is_photo_deposition_etch():
    order = expansion_order(variant(BASE, 22))
    assert order[:3] == [(24, "Photo"), (25, "Deposition"), (26, "Etch")]
    assert order_holds(order)
    assert not order_holds([(25, "Deposition"), (26, "Photo"), (26, "Etch")])


def test_photo_limit_matches_hand_calc():
    # docs/FAB_MODEL.md 6장: Photo 90% 도달 투입량 23.1
    assert photo_limit_starts(BASE) == pytest.approx(23.1, abs=0.05)
    # 처리 시간이 10% 길면 한계가 1/1.1배
    assert photo_limit_starts(scale_groups(BASE, "process_min", 1.1, ["Photo"])) == pytest.approx(23.1 / 1.1, abs=0.05)


def test_crossover_photo_time_where_deposition_becomes_first():
    # Photo 90% 한계 = Deposition 90% 한계(24.66)가 되는 Photo 처리 시간 배수 = 23.10 / 24.66 ≈ 0.937
    c = crossover(BASE, lambda p, v: scale_groups(p, "process_min", v, ["Photo"]), 0.5, 1.5)
    dep = 0.9 * 4 * 1440 * 0.8562 / 180
    assert c == pytest.approx(photo_limit_starts(BASE) / dep, abs=0.002)
    # MTBF는 모든 그룹에 같이 곱하므로 0.3~3배 안에서는 순위가 안 바뀐다
    assert crossover(BASE, lambda p, v: scale_groups(p, "mtbf_h", v), 0.3, 3.0) is None


def test_scenarios_one_at_a_time():
    sc = scenarios(BASE)
    assert len(sc) == 1 + 2 * len(FACTORS)
    for s in sc:
        if s["factor"] != "starts":
            assert s["params"]["release"]["lots_per_day"] == 24
    clean = next(s for s in sc if s["factor"] == "clean_min" and s["level"] == "high")
    assert clean["params"]["groups"]["Clean"]["batch"]["min_lots"] == 4
    assert set_clean_min_batch(BASE, 2)["groups"]["Clean"]["batch"]["min_lots"] == 2
    assert BASE["groups"]["Clean"]["batch"]["min_lots"] == 3


def test_tornado_rows_sorted_by_swing_and_inf_first():
    summary = [{"factor": "base", "level": "base", "m": 5.0}]
    swings = {"starts": (1.0, math.inf), "photo_pt": (4.0, 6.0)}
    for f in FACTORS:
        lo, hi = swings.get(f.key, (4.5, 5.5))
        summary += [{"factor": f.key, "level": "low", "m": lo}, {"factor": f.key, "level": "high", "m": hi}]
    rows = tornado_rows(summary, "m")
    assert rows[0]["factor"] == "starts" and math.isinf(rows[0]["swing"])
    assert rows[1]["factor"] == "photo_pt" and rows[1]["swing"] == pytest.approx(2.0)
    assert all(r["base"] == 5.0 for r in rows)
