import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_structure as st  # noqa: E402


@pytest.fixture(scope="module")
def data():
    """알고 있는 구조로 만든 자료: 로트 수준 + 계단형 순번 + 0.1 x SF6 시간."""
    rng = np.random.default_rng(0)
    out = pd.DataFrame([(lot, w) for lot in range(1, 11) for w in range(1, 11)], columns=["lot", "wafer"])
    out["day"] = out.lot.astype(str)
    for c in set(st.EXPLORED) | set(st.LOG_COLUMNS):
        out[c] = rng.normal(size=len(out))
    out[st.TIME], out["idle_s"] = 429 + rng.normal(0, 1.5, len(out)), 0.0
    step = -1 / (1 + np.exp(-(out.wafer - 5)))
    out[st.TARGET] = 44 + rng.normal(0, .15, 10)[out.lot - 1] + step + .1 * (out[st.TIME] - 429) + rng.normal(0, .04, len(out))
    return out


def split(data):
    return data[data.lot <= 7].reset_index(drop=True), data[data.lot > 7].reset_index(drop=True)


@pytest.mark.parametrize("condition", st.CONDITIONS)
@pytest.mark.parametrize("inputs, curve", [("sf6", "smooth"), ("old", "line"), ("sf6+sensors", "each"), ("sf6+matching", "smooth")])
def test_only_returned_depths_are_used(data, inputs, curve, condition):
    train, test = split(data)
    model = st.Depth(train, inputs, curve)
    before, known = st.forecast(model, train, test, condition, 1), st.returned(test, condition, 1)
    assert not known[np.triu_indices(len(test))].any()      # 자신과 나중 웨이퍼는 절대 쓰지 않는다
    for i in (4, 12, 29):
        spoiled = test.copy()
        spoiled.loc[~known[i], st.TARGET] += 50
        after = st.forecast(model, train, spoiled, condition, 1)
        assert after.predicted_um[i] == pytest.approx(before.predicted_um[i])


def test_first_m_uses_exactly_the_first_m_wafers_of_each_lot(data):
    _, test = split(data)
    known = st.returned(test, "first2")
    assert set(test.wafer[known.any(0)]) == {1, 2}


def test_smooth_curve_beats_line_when_the_truth_is_a_step(data):
    train, test = split(data)
    error = {c: st.rmse(st.forecast(st.Depth(train, "sf6", c), train, test, "all")) for c in ("line", "smooth")}
    assert error["smooth"] < .07 < error["line"]


def test_known_sf6_slope_is_recovered(data):
    table, facts = st.explore(split(data)[0])
    assert facts["sf6_slope_um_per_s"] == pytest.approx(.1, abs=.01)
    assert table.input.iloc[0] == st.TIME


def test_prediction_range_covers_about_ninety_percent(data):
    train, test = split(data)
    parts = pd.concat([st.forecast(st.Depth(train[train.lot != l], "sf6", "smooth"), train[train.lot != l], train[train.lot == l], "all") for l in range(1, 8)])
    runs = st.forecast(st.Depth(train, "sf6", "smooth"), train, test, "all")
    covered = (runs.error_um.abs() <= st.widening(parts) * runs.sd_um).mean()
    assert .75 <= covered <= 1


def test_unusual_rule_never_reads_depth(data):
    train, test = split(data)
    test.loc[3, "lead_in_s"], test.loc[7, "idle_s"] = 99, 600
    flagged = st.unusual(train, test)
    assert list(np.flatnonzero(flagged)) == [3, 7]
    assert flagged.equals(st.unusual(train.drop(columns=st.TARGET), test.drop(columns=st.TARGET)))


def test_adopted_range_is_set_without_the_test_lot(data):
    train, test = split(data)
    test = test.drop(columns="day").assign(day=test.lot.astype(str))
    a = st.adopted_range(train, test)
    b = st.adopted_range(train, test.assign(**{st.TARGET: test[st.TARGET] + 50}))
    assert a.half_width_um.equals(b.half_width_um) and np.allclose(a.predicted_um, b.predicted_um)
    assert not b.covered.any()
