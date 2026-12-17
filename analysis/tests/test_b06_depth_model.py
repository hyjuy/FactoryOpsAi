import h5py
import numpy as np
import pandas as pd
import pytest

from experiments import b06_depth_model as b06


def tables(lots=7, wafers=10, seed=0):
    """깊이가 로트 안 순번과 SF6 시간으로만 정해지는 합성 자료."""
    rng = np.random.default_rng(seed)
    rows = pd.DataFrame([{"day": f"2024-07-{d + 1:02d}", "wafer": w} for d in range(lots) for w in range(1, wafers + 1)])
    features, oes, quality = rows.copy(), rows.copy(), rows.copy()
    for frame, columns in ((features, b06.FEATURES + b06.TIMES), (oes, b06.RATIO), (quality, b06.QUALITY)):
        for c in columns:
            frame[c] = rng.normal(size=len(rows))
    features["seq"] = np.arange(1, len(rows) + 1)
    features[b06.TARGET] = 44 - 0.1 * rows.wafer + 0.2 * features.Sf6Seconds
    return features, oes, quality


def mae(data, name):
    return b06.summarize(b06.evaluate(data, [name], "lot_holdout")).mae_um[0]


def test_position_is_within_lot_and_global_counter_is_rejected():
    features, oes, quality = tables()
    data = b06.prepare(features, oes, quality)
    assert data.groupby("day").wafer.apply(list).map(lambda x: x == list(range(1, 11))).all()
    assert not any("seq" in b06.MODELS[name] for name in b06.AUTO)
    broken = [t.assign(wafer=features.seq) for t in (features, oes, quality)]
    with pytest.raises(ValueError, match="순번"):
        b06.prepare(*broken)


def test_prepare_rejects_lost_wafers_and_blank_inputs():
    features, oes, quality = tables()
    with pytest.raises(ValueError, match="서로 다르다"):
        b06.prepare(features, oes.iloc[:-1], quality)
    features.loc[0, "Sf6Seconds"] = np.nan
    with pytest.raises(ValueError, match="빈 값"):
        b06.prepare(features, oes, quality)


def test_recovers_signal_and_fails_on_shuffled_target():
    data = b06.prepare(*tables())
    assert mae(data, "sensors") < 0.05 < mae(data, "wrong_seq")
    assert max(b06.shuffled_r2(data, "sensors", 5)) < 0.2


@pytest.mark.parametrize("mode", ["lot_holdout", "chronological"])
def test_test_lot_targets_never_change_predictions(mode):
    data = b06.prepare(*tables())
    last = data.day == data.day.max()
    changed = data.copy()
    changed.loc[last, b06.TARGET] += 100
    a, b = (b06.evaluate(d, b06.AUTO, mode, "auto") for d in (data, changed))
    a, b = (r[r.day == data.day.max()] for r in (a, b))
    assert a.chosen.tolist() == b.chosen.tolist()
    np.testing.assert_allclose(a.predicted_um, b.predicted_um)


def test_chronological_uses_only_earlier_lots():
    data = b06.prepare(*tables())
    sixth = sorted(data.day.unique())[5]
    changed = data.copy()
    changed.loc[data.day > sixth, b06.TARGET] += 100
    a, b = (b06.evaluate(d, ["sensors"], "chronological") for d in (data, changed))
    a, b = (r[r.day == sixth] for r in (a, b))
    np.testing.assert_allclose(a.predicted_um, b.predicted_um)


def test_oes_quality_counts_missing_samples(tmp_path):
    time = np.arange(0, 40.02, 0.04)
    lost = time[(time < 10) | (time >= 20)]
    with h5py.File(tmp_path / "Day_2024_07_02.nc", "w") as h:
        for n, t in ((1, time), (2, time), (3, lost)):
            h[f"Wafer_{n:02}/times"] = t
    q = b06.oes_quality(tmp_path).set_index("wafer")
    assert q.oes_missing_frac[1] == pytest.approx(0, abs=1e-6)
    assert q.oes_missing_frac[3] == pytest.approx(0.25, abs=0.01)
    assert q.oes_max_gap_s[3] == pytest.approx(10.04, abs=0.05)
