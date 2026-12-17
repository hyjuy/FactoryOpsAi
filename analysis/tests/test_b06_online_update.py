import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_depth_model as b06  # noqa: E402
from experiments import b06_online_update as online  # noqa: E402

DAYS = [f"2024-07-{d:02}" for d in range(1, 8)]


def frame():
    rng = np.random.default_rng(3)
    data = pd.DataFrame([(d, w) for d in DAYS for w in range(1, 8)], columns=["day", "wafer"])
    for c in {c for cols in online.INPUTS.values() for c in cols} - {"wafer"}:
        data[c] = rng.normal(size=len(data))
    lot = data.day.map(dict(zip(DAYS, rng.choice([-3, 3], len(DAYS)))))
    data[online.TARGET] = 40 + lot - 0.1 * data.wafer + rng.normal(0, .01, len(data))
    return data


def parts(data):
    return data[data.day != DAYS[2]], data[data.day == DAYS[2]]


@pytest.mark.parametrize("schedule", online.SCHEDULES)
def test_only_returned_measurements_of_earlier_wafers_are_available(schedule):
    for seed in online.SEEDS:
        known = online.measured_before(list(range(1, 11)), schedule, seed)
        assert all(j < w for w, js in known.items() for j in js)
        if schedule.startswith("first"):
            assert max(len(v) for v in known.values()) == int(schedule[5:])


@pytest.mark.parametrize("schedule", online.SCHEDULES)
@pytest.mark.parametrize("method", online.METHODS)
@pytest.mark.parametrize("inputs", list(online.INPUTS))
def test_prediction_ignores_own_later_and_unmeasured_labels(inputs, method, schedule):
    data = frame()
    train, test = parts(data)
    before = online.predict_lot(train, test, inputs, method, schedule, (10.0, 1.0))
    known = online.measured_before(list(test.wafer), schedule)
    for i, w in enumerate(test.wafer):
        spoiled = test.copy()
        spoiled.loc[~spoiled.wafer.isin(known[w]), online.TARGET] = 1e6
        assert online.predict_lot(train, spoiled, inputs, method, schedule, (10.0, 1.0))[i] == pytest.approx(before[i], abs=1e-9)


@pytest.mark.parametrize("method", online.METHODS)
@pytest.mark.parametrize("inputs", list(online.INPUTS))
def test_measuring_first_wafers_removes_a_lot_wide_shift(inputs, method):
    train, test = parts(frame())
    error = {s: np.abs(online.predict_lot(train, test, inputs, method, s, (1000.0, .1)) - test[online.TARGET])[3:].mean() for s in ("none", "first3")}
    assert error["first3"] < error["none"] / 2


def test_offset_without_measurement_is_the_adopted_b06_model_within_the_seen_range():
    train, test = parts(frame())
    columns = b06.BASE
    limited = test.assign(**{c: test[c].clip(train[c].min(), train[c].max()) for c in columns})
    expected = b06.fit_predict(train, limited, columns, 10.0)
    assert np.allclose(online.predict_lot(train, test, "ours", "offset", "none", (10.0, 1.0)), expected)


def test_both_methods_get_the_same_wafers_inputs_and_settings():
    data = frame()
    jobs = {m: online.evaluate((data, "ours", m, "first2", "lot_holdout")) for m in online.METHODS}
    same = ["day", "wafer", "actual_um", "measured_used"]
    assert jobs["offset"][same].equals(jobs["bayes"][same])


def test_bayes_matches_the_closed_form_for_one_lot_effect():
    X, y = np.zeros((6, 1)), np.array([1., 1, 1, -1, -1, -1])
    lots = np.array(list("aaabbb"))
    assert online.bayes(X, y, lots, np.zeros((1, 1)), "a", 1.0, 2.0) == pytest.approx(3 / (3 + 2))
    assert online.bayes(X, y, lots, np.zeros((1, 1)), "new", 1.0, 2.0) == pytest.approx(0)


def test_unseen_extreme_input_does_not_blow_up_the_bayesian_model():
    train, test = parts(frame())
    column = online.HISTORY[-3]
    at_edge, beyond = test.copy(), test.copy()
    at_edge[column], beyond[column] = train[column].max(), 1e6
    a, b = (online.predict_lot(train, x, "mit", "bayes", "all", (1.0, 1.0)) for x in (at_edge, beyond))
    assert np.array_equal(a, b)
