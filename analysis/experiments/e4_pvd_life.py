"""E4 · PVD(AlCu) 타깃 수명과 막 두께: 교체 뒤 길들이기, 다음 웨이퍼 두께 예측.

실행: python analysis/experiments/e4_pvd_life.py   (약 30초)
기준: 스퍼터 두께 Run-to-Run 보정에 쓰는 EWMA와 이중 EWMA(Smith 외 1998, Chen 외 2007 계열의 표준 식).
원문 전체를 구하지 못해 논문 재현이 아니라 같은 계열의 비교 기준이다.
2023년까지로 곡선과 계수를 정하고 2024년 이후를 한 번 채점한다. 값은 배포자가 임의로 배율을 바꾼 단위다.
"""
from __future__ import annotations

import argparse
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "analysis/output/raw/infineon-pvd/apc_spc_AlCu_inputs_outputs.csv"
OUT = ROOT / "analysis/output/e4"
SPLIT = "2024-01-01"
KNOTS = [1.5, 2.5, 4, 6, 10, 16, 30, 60, 100, 160, 220, 280, 340, 400, 450]
LAMBDAS = (.05, .1, .2, .3, .4, .5, .6, .7, .8)
DRIFTS = (.01, .02, .05, .1, .2)


def load(path: Path = RAW) -> pd.DataFrame:
    d = pd.read_csv(path, sep=";", skiprows=1, low_memory=False)
    d = pd.DataFrame({"chamber": d.equipment, "t": pd.to_datetime(d.runstart), "life": d.LIFE_TARGET_RUN_A, "y": d.mean_thickness,
                      "stable": d.stable_state, "bad_rho": (d.quality_resistivity == "bad").astype(int)})
    d = d.sort_values(["chamber", "t"], kind="stable").reset_index(drop=True)
    d["new_target"] = d.groupby("chamber").life.diff() < -.5
    d["cycle"] = d.groupby("chamber").new_target.cumsum()
    d["train"] = d.t < SPLIT
    return d


def life_curve(train: pd.DataFrame) -> np.ndarray:
    """챔버 평균을 뺀 두께를 수명 구간별로 평균한 꺾은선."""
    mid = np.sqrt(np.array(KNOTS[:-1]) * np.array(KNOTS[1:]))
    r = train.y - train.groupby("chamber").y.transform("mean")
    m = r.groupby(np.digitize(train.life, mid)).mean().reindex(range(len(KNOTS))).interpolate(limit_direction="both")
    return m.to_numpy()


def forecast(d: pd.DataFrame, start: dict, lam: float, drift: float = 0., curve=None) -> np.ndarray:
    """챔버마다 앞 웨이퍼들의 측정값만으로 다음 웨이퍼 두께를 예측한다."""
    base = np.zeros(len(d)) if curve is None else np.interp(np.log(d.life), np.log(KNOTS), curve)
    p, y = np.empty(len(d)), d.y.to_numpy()
    for c, idx in d.groupby("chamber").indices.items():
        a, s = start[c], 0.
        for i in idx:
            p[i] = base[i] + a + s
            e = y[i] - p[i]
            a, s = a + s + lam * e, s + drift * e
    return p


def rmse(e) -> float:
    return float(np.sqrt(np.mean(np.square(e))))


def evaluate(d: pd.DataFrame):
    tr = d.train.to_numpy()
    start, curve = d[tr].groupby("chamber").y.mean().to_dict(), life_curve(d[tr])
    fit = lambda grid, cv: min(grid, key=lambda g: rmse((d.y - forecast(d, start, *g, cv))[tr]))
    single, double = [(l, 0.) for l in LAMBDAS], list(product(LAMBDAS, DRIFTS))
    chosen = {"보정 없음(챔버 평균)": ((0., 0.), None), "EWMA": (fit(single, None), None), "이중 EWMA": (fit(double, None), None),
              "수명 곡선 + EWMA(제안)": (fit(single, curve), curve)}
    pred = {k: forecast(d, start, *g, cv) for k, (g, cv) in chosen.items()}
    te, early, pct = ~tr, d.life.to_numpy() < 10, 100 / d.y[~tr].mean()
    rows = [{"method": k, "lambda": chosen[k][0][0], "drift": chosen[k][0][1], "train_rmse_pct": rmse((d.y - p)[tr]) * pct,
             "test_rmse_pct": rmse((d.y - p)[te]) * pct, "test_after_change_pct": rmse((d.y - p)[te & early]) * pct,
             "test_later_pct": rmse((d.y - p)[te & ~early]) * pct, "test_over_2pct": float((np.abs(d.y - p)[te] * pct > 2).mean())} for k, p in pred.items()]
    best = min(("EWMA", "이중 EWMA"), key=lambda k: rmse((d.y - pred[k])[tr]))
    sq = {k: pd.Series(np.square((d.y - pred[k])[te])).groupby(d.chamber[te]).agg(["sum", "size"]) for k in (best, "수명 곡선 + EWMA(제안)")}
    rng, ch, boot = np.random.default_rng(0), sq[best].index, []
    r = lambda q, c: np.sqrt(q.loc[c, "sum"].sum() / q.loc[c, "size"].sum())
    new = sq["수명 곡선 + EWMA(제안)"]
    for _ in range(4000):
        c = rng.choice(ch, len(ch))
        boot.append(1 - r(new, c) / r(sq[best], c))
    gain = {"baseline": best, "rmse_reduction": 1 - r(new, ch) / r(sq[best], ch), "low": np.quantile(boot, .025), "high": np.quantile(boot, .975),
            "chambers_better": int(((new["sum"] < sq[best]["sum"])).sum()), "chambers": len(ch)}
    return pd.DataFrame(rows), pd.DataFrame([gain]), curve


def break_in(d: pd.DataFrame) -> pd.DataFrame:
    """같은 타깃의 사용량 20~100 구간 중앙값과 비교한 교체 직후 두께."""
    key = d.chamber + "_" + d.cycle.astype(str)
    ok = d.life.between(20, 100)
    dev = (d.y / key.map(d[ok].groupby(key[ok]).y.median()) - 1) * 100
    bins = pd.cut(d.life, [1, 2, 3, 4, 5.7, 8, 12, 20, 100, 200, 300, 480])
    return pd.concat([pd.DataFrame({"n": dev[m].groupby(bins[m], observed=True).count(), "median_pct": dev[m].groupby(bins[m], observed=True).median(),
                                    "bad_rho_share": d.bad_rho[m].groupby(bins[m], observed=True).mean(), "stable_flag": d.stable[m].groupby(bins[m], observed=True).mean()})
                      .reset_index().assign(period=n) for n, m in (("2022~2023", d.train & (d.t >= "2022-01-01")), ("2024~2025", ~d.train))])


def main(raw: Path = RAW, out: Path = OUT):
    out.mkdir(parents=True, exist_ok=True)
    d = load(raw)
    table, gain, curve = evaluate(d)
    for n, t in (("forecast", table), ("gain", gain), ("life_curve", pd.DataFrame({"life": KNOTS, "effect": curve})), ("break_in", break_in(d))):
        t.to_csv(out / f"{n}.csv", index=False, float_format="%.5g")
        print(t.round(4).to_string(index=False), "\n")
    print("타깃 교체 추정", int(d.new_target.sum()), "학습", int(d.train.sum()), "시험", int((~d.train).sum()))
    return table, gain


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw", type=Path, default=RAW)
    p.add_argument("--out", type=Path, default=OUT)
    x = p.parse_args()
    main(x.raw, x.out)
