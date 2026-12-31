"""E4 비교 · 2026년 온라인 가상계측 GRAPE(arXiv 2611.00806)와 PVD 두께 예측 겨루기.

실행: python analysis/experiments/e4_vs_grape.py   (약 1분)
GRAPE는 논문과 공개 저장소(커밋 902b722)의 계산식을 numpy로 직접 옮긴 것이다. 공식 코드를 실행한 결과가 아니다.
규칙: 2022년까지 학습, 2023년으로 설정 고르기, 2024년 이후 채점. 모든 방법이 같은 웨이퍼를 시간 순서로 받는다.
GRAPE는 그 웨이퍼의 센서값까지 쓰고, 수명 곡선 + EWMA는 증착 전에 아는 수명과 지난 측정만 쓴다.
"""
from __future__ import annotations

import argparse
import sys
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "analysis"))
from experiments import e4_pvd_life as e4  # noqa: E402

FIT_END, TUNE_END = "2023-01-01", "2024-01-01"
GRID = list(product((1, 10, 100, 1000, 10000), (50, 100), (5, 10, 50), (.01, .05, .1, .5)))  # 논문 공개 설정의 탐색 범위


def load(path: Path):
    raw = pd.read_csv(path, sep=";", skiprows=1, low_memory=False)
    first, last = raw.columns.get_loc("AMPS_TARGET_20_90_DELTA_DEP1"), raw.columns.get_loc("RAW_VALUE_1")
    d = pd.DataFrame({"chamber": raw.equipment, "machine": raw.machine, "t": pd.to_datetime(raw.runstart), "life": raw.LIFE_TARGET_RUN_A, "y": raw.mean_thickness})
    X = raw.iloc[:, first:last].apply(pd.to_numeric, errors="coerce")
    order = d.sort_values("t", kind="stable").index
    d, X = d.loc[order].reset_index(drop=True), X.loc[order].reset_index(drop=True)
    fit = (d.t < FIT_END).to_numpy()
    X = X.loc[:, (X[fit].isna().mean() < .95) & (X[fit].std() > 0)]  # 논문처럼 95% 넘게 빈 센서는 뺀다
    X = X.fillna(X[fit].median())
    return d, ((X - X[fit].mean()) / X[fit].std()).to_numpy(), fit, ((d.t >= FIT_END) & (d.t < TUNE_END)).to_numpy()


def grape(X, y, fit, keys, stop, alpha, nf, na, ema, lr=.01, n_min=10):
    """ridge + 센서 보정(NLMS) + 장비·챔버 계층 EMA + 급변 추적. 예측한 뒤에만 정답을 받는다."""
    corr = np.abs(np.nan_to_num([np.corrcoef(X[fit, j], y[fit])[0, 1] for j in range(X.shape[1])]))
    X = X[:, np.argsort(corr)[::-1][:nf]]
    A, b = X[fit] - X[fit].mean(0), y[fit] - y[fit].mean()
    coef = np.linalg.solve(A.T @ A + alpha * np.eye(A.shape[1]), A.T @ b)
    ridge = (X - X[fit].mean(0)) @ coef + y[fit].mean()
    res = y[fit] - ridge[fit]
    rc = np.abs(np.nan_to_num([np.corrcoef(X[fit, j], res)[0, 1] for j in range(X.shape[1])]))
    Xa = X[:, np.argsort(rc)[::-1][:na]]
    gate = max(np.percentile(np.abs(res), 96), 1e-6)
    lo, hi = np.percentile(y[fit], [1, 99])
    pad = max(2., 6 * gate)
    w, fast, stats = np.zeros(Xa.shape[1]), 0., {"all": [0., 0]}
    p = np.full(len(y), np.nan)
    for i in np.flatnonzero(~fit)[:stop]:
        x, names = Xa[i], (("eqp", keys[i][0]), ("ch", keys[i][1]), ("both", keys[i]))
        seen = [stats["all"]] + [stats[k] for k in names if k in stats]
        rel = [n / (n + n_min) for _, n in seen]
        ctx = sum(m * r for (m, _), r in zip(seen, rel)) / sum(rel) if sum(rel) else 0.
        base = np.clip(ridge[i] + w @ x + ctx, lo - 1, hi + 1)
        p[i] = np.clip(base + (fast if abs(fast) >= gate else 0.), lo - pad, hi + pad)
        yt = np.clip(y[i], lo - pad, hi + pad)
        yb = np.clip(yt, lo - 1, hi + 1)
        fast = .5 * fast + .5 * (yt - base)
        w = w + lr * (yb - base) * x / (x @ x + 1e-3)
        r = yb - ridge[i] - w @ x
        for k in ("all", *names):
            if k in stats:
                stats[k] = [(1 - ema) * stats[k][0] + ema * r, stats[k][1] + 1]
            else:
                stats[k] = [r, 1]
    return p


def main(raw: Path = e4.RAW, out: Path = e4.OUT):
    out.mkdir(parents=True, exist_ok=True)
    d, X, fit, tune = load(raw)
    test = ~(fit | tune)
    keys = list(zip(d.machine, d.chamber))
    mu, sd = d.y[fit].mean(), d.y[fit].std()
    curve = e4.life_curve(d[fit])
    base = np.interp(np.log(d.life), np.log(e4.KNOTS), curve)
    start = {c: mu for c in d.chamber.unique()} | d[fit].groupby("chamber").y.mean().to_dict()  # 2023년 이후 처음 나온 챔버는 전체 평균에서 시작
    err = lambda p, m: e4.rmse((d.y - p)[m])

    def tuned(offset):
        z = ((d.y - offset - mu) / sd).to_numpy()
        go = lambda g, stop: grape(X, z, fit, keys, stop, *g) * sd + mu + offset
        best = min(GRID, key=lambda g: err(go(g, int(tune.sum())), tune))
        return go(best, None), best

    lam = {n: min(e4.LAMBDAS, key=lambda l: err(e4.forecast(d, start, l, 0., c), tune)) for n, c in (("e", None), ("c", curve))}
    pred = {"GRAPE(2026, 직접 옮김)": tuned(0.), "EWMA(바닥선)": (e4.forecast(d, start, lam["e"]), lam["e"]),
            "수명 곡선 + EWMA(제안)": (e4.forecast(d, start, lam["c"], 0., curve), lam["c"]),
            "GRAPE + 수명 곡선(개선안)": tuned(base)}
    pct, young, ch = 100 / d.y[test].mean(), (d.life < 10).to_numpy(), d.chamber[test].unique()
    table = pd.DataFrame([{"method": k, "setting": str(s), "tune_rmse_pct": err(p, tune) * pct, "test_rmse_pct": err(p, test) * pct,
                           "test_after_change_pct": err(p, test & young) * pct, "test_later_pct": err(p, test & ~young) * pct,
                           "test_mae_pct": float(np.abs(d.y - p)[test].mean() * pct), "test_r2": 1 - ((d.y - p)[test] ** 2).sum() / ((d.y[test] - d.y[test].mean()) ** 2).sum()}
                          for k, (p, s) in pred.items()])
    sq = {k: ((d.y - p)[test] ** 2).groupby(d.chamber[test]).sum() for k, (p, _) in pred.items()}
    ref, rng, rows = sq["GRAPE(2026, 직접 옮김)"], np.random.default_rng(0), []
    for k in list(pred)[1:]:
        gain = lambda c: 1 - np.sqrt(sq[k].loc[c].sum() / ref.loc[c].sum())
        boot = [gain(rng.choice(ch, len(ch))) for _ in range(4000)]
        rows.append({"method": k, "rmse_reduction_vs_grape": gain(ch), "low": np.quantile(boot, .025), "high": np.quantile(boot, .975),
                     "chambers_better": int((sq[k] < ref).sum()), "chambers": len(ch)})
    for n, t in (("vs_grape", table), ("vs_grape_gain", pd.DataFrame(rows))):
        t.to_csv(out / f"{n}.csv", index=False, float_format="%.5g")
        print(t.round(4).to_string(index=False), "\n")
    print("학습", fit.sum(), "설정 고르기", tune.sum(), "시험", test.sum(), "센서", X.shape[1])
    return table


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw", type=Path, default=e4.RAW)
    p.add_argument("--out", type=Path, default=e4.OUT)
    a = p.parse_args()
    main(a.raw, a.out)
