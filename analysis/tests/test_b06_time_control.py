import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_time_control as tc  # noqa: E402


@pytest.fixture(scope="module")
def world():
    """진짜 효과가 0.11 µm/초인 가상 로트 10개."""
    rng = np.random.default_rng(0)
    data = pd.DataFrame([(lot, w) for lot in range(1, 11) for w in range(1, 11)], columns=["lot", "wafer"])
    data["day"] = data.lot.astype(str)
    data[tc.TIME] = rng.choice([424.8, 426.6, 429.4, 430.6], len(data))
    data[tc.TARGET] = tc.GOAL_UM + rng.normal(0, .1, 10)[data.lot - 1] - .1 * (data.wafer - 5.5) + .11 * (data[tc.TIME] - 429) + rng.normal(0, .04, len(data))
    train, test = data[data.lot <= 7], data[data.lot > 7]
    return tc.Depth(train, "sf6", "smooth"), train, test


def run(world, policy, effect=.11, test=None, seed=0):
    model, train, original = world
    test = original if test is None else test
    return tc.control(model, train, test, policy, effect, seed, test[tc.TARGET].to_numpy())


@pytest.mark.parametrize("policy", tc.POLICIES)
def test_no_effect_means_no_change_in_depth(world, policy):
    assert np.allclose(run(world, policy, effect=0.).depth_um, world[2][tc.TARGET])


def test_each_added_control_reduces_the_error_when_the_truth_matches(world):
    error = [tc.rmse(run(world, p)) for p in ("none", "equal_time", "recipe", "recipe_measured")]
    assert error == sorted(error, reverse=True) and error[-1] < .08


def test_perfect_end_prediction_hits_the_goal(world):
    assert run(world, "end_prediction").error_um.abs().max() < .03


@pytest.mark.parametrize("policy", ["equal_time", "recipe", "recipe_measured", "recipe_delayed"])
def test_time_is_set_without_the_wafers_own_or_later_depth(world, policy):
    before = run(world, policy, seed=1)
    for i in (0, 4, 17):
        spoiled = world[2].copy()
        spoiled.iloc[i:, spoiled.columns.get_loc(tc.TARGET)] += 5
        assert run(world, policy, test=spoiled, seed=1).time_s[i] == before.time_s[i]


def test_limits_are_respected(world):
    usual = world[1][tc.TIME].median()
    assert not run(world, "recipe_observed_range").outside.any()
    cycles = (run(world, "recipe_whole_cycles").time_s - usual) / tc.CYCLE_S
    assert np.allclose(cycles, cycles.round(), atol=.03)


def test_slope_is_recovered(world):
    assert tc.slope(pd.concat(world[1:])) == pytest.approx(.11, abs=.01)
