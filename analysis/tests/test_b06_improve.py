import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_improve as imp  # noqa: E402

TARGET = imp.b06.TARGET


@pytest.fixture(scope="module")
def data():
    rng = np.random.default_rng(0)
    out = pd.DataFrame([(lot, w) for lot in range(1, 11) for w in range(1, 7)], columns=["lot", "wafer"])
    out["day"] = out.lot.astype(str)
    for c in {c for f in imp.FEATURES.values() for c in f} - {"wafer"}:
        out[c] = rng.normal(size=len(out))
    out[TARGET] = 44 + rng.normal(0, .3, 10)[out.lot - 1] - .1 * out.wafer + rng.normal(0, .03, len(out))
    return out


@pytest.mark.parametrize("condition", imp.CONDITIONS)
@pytest.mark.parametrize("choice", [("times_start", False, False, False), ("times_start", True, True, True)])
def test_own_and_later_depths_do_not_change_a_prediction(data, choice, condition):
    before = imp.final(data, choice, condition)
    spoiled = data.copy()
    n = 8   # 채점 로트의 9번째 웨이퍼부터 깊이를 바꾼다
    rows = spoiled.index[spoiled.lot > imp.TRAIN_LOTS][n:]
    spoiled.loc[rows, TARGET] += 100
    after = imp.final(spoiled, choice, condition)
    a, b = (r[r.seed == 0].error_um.to_numpy() for r in (before, after))
    assert np.allclose(a[:n], b[:n])
    assert b[n] - a[n] == pytest.approx(-100)   # 예측은 그대로이고 정답만 달라졌다


def test_selection_refuses_scoring_lots(data):
    with pytest.raises(ValueError):
        imp.develop((data, imp.CURRENT))


def test_without_measurement_scoring_lots_never_enter_training(data):
    spoiled = data.copy()
    spoiled.loc[spoiled.lot > imp.TRAIN_LOTS, TARGET] = 0
    a, b = (imp.final(d, ("times", False, False, False), "none").error_um.to_numpy() + d.loc[d.lot > 7, TARGET].to_numpy() for d in (data, spoiled))
    assert np.allclose(a, b)


def test_measuring_lots_helps_when_lots_differ(data):
    score = {c: imp.rmse(imp.final(data, ("times", False, False, False), c)) for c in ("none", "all")}
    assert score["all"] < score["none"]


def test_unusual_rule_uses_inputs_only(data):
    train, test = data[data.lot <= 7], data[data.lot > 7].copy()
    test.iloc[3, test.columns.get_loc("lead_in_s")] = 50
    flagged = imp.unusual(train, test)
    assert list(np.flatnonzero(flagged)) == [3]
    assert flagged.equals(imp.unusual(train.assign(**{TARGET: 0}), test.assign(**{TARGET: 0})))
