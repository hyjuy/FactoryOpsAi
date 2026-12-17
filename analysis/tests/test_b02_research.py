import os
import sys
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b02_research_depth as depth  # noqa: E402
from experiments import b02_research_preprocessing as pre  # noqa: E402

DAYS = [f"2024-07-{d:02}" for d in range(1, 11)]
KEYS = [(d, w) for d in DAYS for w in range(1, 4)]


def signal(cycles=100, period=6.0, shift=1.0):
    """SF6 3초 / C4F8 3초를 반복하는 장비 신호와, shift초 어긋난 OES 신호."""
    t = np.arange(0, cycles * period + 40, 0.2)
    on = (t >= 20) & (t < 20 + cycles * period)
    sf6 = on & (((t - 20) % period) >= 3)
    s = np.arange(0, t[-1] - 2, 0.04)
    clock = s + shift
    lit = (clock >= 20) & (clock < 20 + cycles * period)
    etch = lit & (((clock - 20) % period) >= 3)
    f = np.where(etch, 900.0, np.where(lit, 100.0, 0.0))
    c = np.where(etch, 100.0, np.where(lit, 900.0, 0.0))
    return t, on * 2800.0, sf6 * 600.0, s, np.array([f, f, c])


def test_each_lot_is_in_one_role_and_every_lot_is_tested_once():
    splits = pre.lot_splits(KEYS)
    days = lambda keys: {k.day.isoformat() for k in keys}
    assert sorted(d for x in splits for d in days(x.test)) == DAYS
    for x in splits:
        assert days(x.train) | days(x.validation) | days(x.test) == set(DAYS)
        assert (len(days(x.train)), len(days(x.validation)), len(days(x.test))) == (8, 1, 1)


def test_augmentation_rejects_validation_and_test_wafers_as_source_or_donor():
    split = pre.lot_splits(KEYS)[0]
    s = np.arange(0, 100, 0.04)
    gap = np.delete(s, slice(500, 530))
    trace, rng = (s, np.ones((3, len(s)))), np.random.default_rng(0)
    good, other = sorted(split.train)[:2]
    for bad in (*sorted(split.test), *sorted(split.validation)):
        with pytest.raises(ValueError):
            pre.transplant(split, bad, trace, {"key": good, "s": gap}, rng)
        with pytest.raises(ValueError):
            pre.transplant(split, good, trace, {"key": bad, "s": gap}, rng)
    moved, _, delta = pre.transplant(split, good, trace, {"key": other, "s": gap}, rng)
    assert len(moved) < len(s) and np.diff(moved).max() > 1 and 0 < delta < 2


def test_denominator_is_fixed_before_detection():
    ref, s = np.arange(10.0, 70, 6), np.delete(np.arange(0, 80, 0.04), slice(700, 720))   # 28.0~28.8초 공백
    ok = ~pre.in_gap(ref, s, pre.HOLD_GAP_S, pre.TOL)
    assert (~ok).sum() == 1
    for found in (ref, ref[:3], np.array([]), np.sort(np.r_[ref, 13.0])):
        r = pre.score(ref, ok, found, s, 0.0)
        assert r["refs"] == 10 and r["held"] == 1
        assert r["matched"] + r["missed"] + r["held"] == r["refs"]
    assert pre.score(ref, ok, np.sort(np.r_[ref, 13.0]), s, 0.0)["extra"] == 1


def test_online_result_does_not_change_when_the_future_is_removed_or_altered():
    t, rf, gas, s, line = signal()
    full = pre.online(t, rf, gas, s, line, 400.0, 0.2)
    assert full is not None and abs(full["shift"] - 1.0) < 0.5
    cut = full["lock"] + 60
    a, b = t <= cut, s + full["shift"] <= cut
    early = pre.online(t[a], rf[a], gas[a], s[b], line[:, b], 400.0, 0.2)
    altered = line.copy()
    altered[:, ~b] = np.random.default_rng(0).uniform(0, 5000, altered[:, ~b].shape)
    noisy = pre.online(t, np.where(a, rf, 9999), np.where(a, gas, 0), s, altered, 400.0, 0.2)
    before = full["alarm"] + full["shift"] <= cut
    assert early["shift"] == noisy["shift"] == full["shift"]
    assert np.array_equal(early["alarm"], full["alarm"][before])
    assert np.array_equal(noisy["alarm"][:before.sum()], full["alarm"][before])


def test_long_gap_is_left_empty_instead_of_interpolated():
    t, rf, gas, s, line = signal()
    hole = (s > 198.5) & (s < 206)
    s2, line2 = s[~hole], line[:, ~hole]
    limited = pre.peaks(s2, line2, np.array([19, 619]), 0.2)
    assert not ((limited > 198.6) & (limited < 205.9)).any()


def depth_frame():
    rng = np.random.default_rng(1)
    frame = pd.DataFrame(KEYS, columns=["day", "wafer"])
    for c in {c for m in depth.MODELS.values() for c in m[1]} - {"wafer"}:
        frame[c] = rng.normal(size=len(frame))
    frame["cycles"] = 100
    frame[depth.TARGET] = 40 - 0.1 * frame.wafer + 0.05 * frame[depth.FEATURES[0]]
    return frame


@pytest.mark.parametrize("name", list(depth.MODELS))
def test_test_lot_labels_and_copies_never_reach_the_prediction(name):
    data = depth_frame()
    copies = data.copy()
    before = depth.evaluate(data, copies, name, "lot_holdout").query("day == '2024-07-04'").predicted_um
    spoiled, bad_copies = data.copy(), copies.copy()
    spoiled.loc[spoiled.day == "2024-07-04", depth.TARGET] = 1e6
    bad_copies.loc[bad_copies.day == "2024-07-04", depth.TARGET] = 1e6
    after = depth.evaluate(spoiled, bad_copies, name, "lot_holdout").query("day == '2024-07-04'").predicted_um
    assert np.array_equal(before, after)


def test_chronological_mode_uses_only_earlier_lots():
    data = depth_frame()
    before = depth.evaluate(data, data, "base", "chronological").query("day == '2024-07-06'").predicted_um
    data.loc[data.day > "2024-07-06", [depth.TARGET, *depth.FEATURES]] = 1e6
    after = depth.evaluate(data, data, "base", "chronological").query("day == '2024-07-06'").predicted_um
    assert np.array_equal(before, after)


def test_pls_with_all_components_equals_least_squares():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(40, 4))
    y = X @ [1, -2, 0.5, 3] + rng.normal(size=40)
    A = np.c_[np.ones(40), X]
    expected = A @ np.linalg.lstsq(A, y, rcond=None)[0]
    assert np.allclose(depth.pls_fit(X, y, 4)(X), expected)


def test_signal_reader_opens_raw_files_read_only():
    source = (Path(pre.__file__).parent / "b02_research_signals.py").read_text(encoding="utf8")
    assert source.count("h5py.File(") == source.count('"r")') == 5
