import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_clean_target as ct  # noqa: E402


@pytest.fixture(scope="module")
def data():
    """단차는 정확하고 산화막 측정만 로트마다 치우친 자료."""
    rng = np.random.default_rng(0)
    out = pd.DataFrame([(lot, w) for lot in range(1, 11) for w in range(1, 11)], columns=["lot", "wafer"])
    out["day"] = out.lot.astype(str)
    for c in ct.b06.BASE[1:]:
        out[c] = rng.normal(size=len(out))
    out[ct.TIME] = 429 + rng.normal(0, 1.5, len(out))
    true = 43.7 + rng.normal(0, .1, 10)[out.lot - 1] - .1 * (out.wafer - 5.5) + .1 * (out[ct.TIME] - 429) + rng.normal(0, .02, len(out))
    out["step_um"] = true + .4
    out["oxide_left_um"] = .4 + rng.normal(0, .15, 10)[out.lot - 1] + rng.normal(0, .05, len(out))
    out[ct.TARGET] = out.step_um - out.oxide_left_um
    return out


def test_predictions_never_use_the_test_lots_unmeasured_depth(data):
    train, test = data[data.lot < 10], data[data.lot == 10]
    spoiled = test.assign(step_um=test.step_um + 5, oxide_left_um=9., **{ct.TARGET: 0.})
    a, b = (ct.run((train, t, "x")).query("measure == 'none'") for t in (test, spoiled))
    assert np.allclose(a.predicted_um, b.predicted_um)


def test_a_measured_wafer_only_helps_later_wafers(data):
    train, test = data[data.lot < 10], data[data.lot == 10]
    spoiled = test.assign(step_um=test.step_um + (test.wafer == 3) * 1.)
    a, b = (ct.run((train, t, "x")).query("model == 'standard' and measure == 'wafer3'") for t in (test, spoiled))
    moved = ~np.isclose(a.predicted_um, b.predicted_um)
    assert list(a.wafer[moved]) == [4, 5, 6, 7, 8, 9, 10]


def test_clean_target_recovers_the_true_depth_better(data):
    runs = pd.concat([ct.run((data[data.lot != l], data[data.lot == l], "leave_lot")) for l in (1, 5, 10)])
    table = ct.score(runs).set_index(["model", "measure"])
    assert table.rmse_clean_um["time_curve", "all"] < .06
    assert table.rmse_clean_um["adopted_clean", "none"] < table.rmse_clean_um["adopted", "none"]


def test_metrology_compares_the_same_points(tmp_path):
    point = {"experiment_key": ["2024-07-02_01"] * 2, "X": [0, 1], "Y": [0, 0], "stepheight": [44., 45.], "postox_thickness": [.3, .5]}
    pd.DataFrame({**point, "postox_thickness_nan": [.3, np.nan]}).to_csv(tmp_path / "Si_Oxide_etch_89_points.csv", index=False)
    pd.DataFrame({k: v[:1] for k, v in point.items()}).assign(postox_thickness=.4).to_csv(tmp_path / "Si_Oxide_etch_9_points.csv", index=False)
    row = ct.metrology(tmp_path).iloc[0]
    assert (row.step_um, row.oxide_filled_points, row.step_shift_um) == (44.5, 1, 0) and row.oxide_shift_um == pytest.approx(-.1)
