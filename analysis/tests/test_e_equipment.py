import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import e1_lam_faults as e1  # noqa: E402
from experiments import e2_gauge_jump as e2  # noqa: E402
from experiments import e3_strikes as e3  # noqa: E402
from experiments import e4_pvd_life as e4  # noqa: E402
from experiments import e4_vs_grape as vs  # noqa: E402


def test_e1_real_time_centering_uses_only_earlier_normal_wafers_of_the_same_experiment():
    rows = [{"name": f"l29{i:02d}", "fault": "x" if i == 3 else ""} for i in range(1, 9)] + [{"name": "l3101", "fault": ""}]
    X = np.arange(9.)[:, None]
    out = e1.causal_center(X, rows)
    assert np.isnan(out[:6]).all() and np.isnan(out[8])  # 앞선 정상 5장이 모이기 전에는 판정하지 않는다
    assert out[6, 0] == 6 - np.mean([0, 1, 3, 4, 5])
    spoiled = X.copy()
    spoiled[[2, 7]] = 99
    assert e1.causal_center(spoiled, rows)[6, 0] == out[6, 0]


def test_e2_finds_and_repairs_jumped_thickness():
    rng = np.random.default_rng(0)
    rows = []
    for w, day in enumerate(["2024-07-02"] * 4 + ["2024-07-05"] * 4 + ["2024-08-01"] * 4):
        for x in range(8):
            true = .30 + .03 * x + .004 * (w == 8) + rng.normal(0, .0005)
            seen = true - .21 * (day == "2024-08-01" and x >= 5)
            rows.append({"experiment_key": f"{day}_{w:02d}", "day": day, "X": x, "Y": 0, "postox_thickness": seen, "preox_thickness": 1., "stepheight": 44., "true": true})
    z = e2.repair(pd.DataFrame(rows))
    assert (z.jump == ((z.day == "2024-08-01") & (z.X >= 5))).all()
    assert (z.postox_fixed - z.true).abs().max() < .003
    assert (z.postox_idw - z.true)[z.jump].abs().max() > .03
    assert np.allclose(z.si_fixed, 44 - z.postox_fixed)


def test_e3_counts_attempts_until_the_main_etch_starts():
    n = 600
    load, refl = np.zeros(n), np.zeros(n)
    load[50:70], refl[50:70] = 100, 1000   # 실패
    load[100:500], refl[100:500] = 1800, 140  # 본식각
    load[520:560] = 1800  # 본식각 뒤 구간은 세지 않는다
    d = pd.DataFrame({"SourceRFLoadPower": load, "SourceRFReflectedPower": refl, "Pressure": .03, "Gas4Flow": 200., "Gas5Flow": 0.})
    a = e3.attempts(d)
    assert list(a.ok) == [False, True] and list(a.start_s) == [10, 20] and a.gas_at_start[0] == "C4F8"


def world(n=400):
    rng = np.random.default_rng(0)
    d = pd.DataFrame({"chamber": np.repeat(["a", "b"], n), "life": np.tile(np.arange(n) % 100 + 2., 2)})
    d["y"] = 100 + 2 * (d.chamber == "b") - 3 * (d.life < 8) + rng.normal(0, .3, 2 * n)
    return d


def test_e4_life_curve_helps_and_forecasts_never_see_the_future():
    d = world()
    curve = e4.life_curve(d)
    start = d.groupby("chamber").y.mean().to_dict()
    with_curve, plain = (e4.forecast(d, start, .3, 0., c) for c in (curve, None))
    assert e4.rmse(d.y - with_curve) < .8 * e4.rmse(d.y - plain)
    later = d.assign(y=np.where(d.index >= 200, d.y + 50, d.y))
    assert np.allclose(e4.forecast(later, start, .3, 0., curve)[:201], with_curve[:201])


def test_grape_port_follows_shift_and_never_sees_the_future():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(500, 6))
    y = X[:, 0] + rng.normal(0, .1, 500)
    y[350:] += 1.5
    fit = np.arange(500) < 200
    keys = [("m", "a")] * 500
    p = vs.grape(X, y, fit, keys, None, 1, 6, 5, .1)
    assert np.isnan(p[fit]).all() and np.abs(p - y)[400:].mean() < .5
    y2 = y.copy()
    y2[300:] = 0
    assert np.allclose(vs.grape(X, y2, fit, keys, None, 1, 6, 5, .1)[200:301], p[200:301])
