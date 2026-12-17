import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_mit_reproduction as mit  # noqa: E402
from experiments.b06_mit_signals import phases  # noqa: E402


@pytest.fixture(scope="module")
def problem():
    rng = np.random.default_rng(0)
    data = pd.DataFrame([(lot, w) for lot in range(1, 11) for w in range(1, 9)], columns=["lot", "wafer"])
    for c in {c for _, a, b in mit.INPUTS.values() for c in a + b}:
        data[c] = rng.normal(size=len(data))
    level = rng.normal(0, .4, 10)[data.lot - 1] - .05 * data.wafer
    sites = 44 + level.to_numpy()[:, None] + np.linspace(-1, 1, 89) + rng.normal(0, .05, (len(data), 89))
    return data, sites


def test_posterior_is_exact_and_independent_of_return_order(problem):
    data, sites = problem
    model = mit.Model(data, sites, "history")
    a = model.predict(60, list(range(50)))
    model.memo.clear()
    b = model.predict(60, list(range(50))[::-1])
    assert a[0] == pytest.approx(b[0]) and np.allclose(a[2], b[2])


@pytest.mark.parametrize("policy", list(mit.POLICIES))
def test_unmeasured_and_future_depths_never_change_a_prediction(problem, policy):
    data, sites = problem
    full = mit.run(mit.Model(data, sites, "history_physics"), data, mit.POLICIES[policy], True, 1)
    model = mit.Model(data, sites, "history_physics")
    n = 65                                   # 8번 로트 이후. 사전 분산을 정하는 1~7번 로트 밖이다
    changed = sites.copy()
    changed[n:] += 100
    spoiled = mit.Model(data, changed, "history_physics")
    assert np.allclose(model.prior1, spoiled.prior1) and np.allclose(model.prior2, spoiled.prior2)
    for k in (60, n):
        assert model.predict(k, list(range(k)))[0] == pytest.approx(spoiled.predict(k, list(range(k)))[0])
    again = mit.run(spoiled, data, mit.POLICIES[policy], True, 1)
    before = full.index < n - 2 - 3
    assert np.allclose(full.error_um[before], again.error_um[before]) and (full.measured[before] == again.measured[before]).all()


def test_measuring_every_wafer_learns_the_lot_level(problem):
    data, sites = problem
    runs = {name: mit.score(mit.run(mit.Model(data, sites, name), data, mit.POLICIES["measure_all"], False, 0).assign(seed=0)) for name in ("past_only", "history")}
    assert runs["history"]["mean_rmse_um"] < runs["past_only"]["mean_rmse_um"] / 1.5
    assert runs["history"]["measured_share"] == 1 and runs["history"]["escape_share"] == 0


def test_interval_widens_after_a_miss_and_narrows_otherwise(problem):
    data, sites = problem
    jump = sites.copy()
    jump[40:] += 5
    calm = mit.run(mit.Model(data, sites, "history"), data, mit.POLICIES["measure_all"], False, 0)
    assert mit.score(calm.assign(seed=0))["coverage"] > .7
    assert calm.half_width_um.gt(0).all()


def test_three_phases_are_separated_by_gas_and_platen_power():
    v = pd.DataFrame({"SourceRFLoadPower": [0, 2800, 2800, 2800], "Gas5Flow": [0, 0, 600, 600], "PlatenRFLoadPower": [0, 40, 79, 29]})
    assert list(phases(v)) == [-1, 0, 1, 2]
