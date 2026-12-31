"""E3 · BOSCH 식각 점화 실패 분석: 시도별 성공률, 잃은 식각 시간, 깊이 설명력.

실행: python analysis/experiments/e3_strikes.py   (약 1분, 원본 Process_data.nc 필요. e2를 먼저 실행)
기준: Li 외(arXiv 2612.06659)는 점화 실패 **횟수**를 장비 기록 입력으로 쓴다. 여기서는 실제로 깎은 **시간**과 비교한다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "analysis"))
from experiments import r3_fdc_bosch as r3  # noqa: E402

OUT = ROOT / "analysis/output/e3"
HZ = 5
MIN_MAIN_S = 60  # 이보다 짧은 RF 구간은 본식각이 아니라 실패한 점화 시도다


def runs(mask: np.ndarray):
    """참인 구간들의 (시작, 끝+1)."""
    e = np.diff(np.r_[0, np.asarray(mask, int), 0])
    return list(zip(np.flatnonzero(e == 1), np.flatnonzero(e == -1)))


def attempts(d: pd.DataFrame) -> pd.DataFrame:
    """본식각이 시작될 때까지의 점화 시도. 앞보기 전력 + 반사 전력으로 RF 인가를 본다."""
    load, refl = d.SourceRFLoadPower.to_numpy(), d.SourceRFReflectedPower.to_numpy()
    lit = load > .5 * load.max()
    rows = []
    for n, (a, b) in enumerate(runs(load + refl > 500), 1):
        ok = lit[a:b].mean() > .5
        rows.append({"attempt": n, "start_s": a / HZ, "seconds": (b - a) / HZ, "ok": ok, "pressure_before": d.Pressure.iloc[max(0, a - 2):a].mean(),
                     "gas_at_start": "SF6" if d.Gas5Flow.iloc[a:a + 3].mean() > 100 else "C4F8" if d.Gas4Flow.iloc[a:a + 3].mean() > 100 else "none",
                     "seconds_to_light": np.flatnonzero(lit[a:b])[0] / HZ if ok else np.nan, "reflected": refl[a:b].mean()})
        if ok and (b - a) / HZ > MIN_MAIN_S:
            break
    return pd.DataFrame(rows)


def load_attempts(raw: Path = r3.RAW) -> pd.DataFrame:
    import h5py

    with h5py.File(raw / "Dictionary_process.nc") as h:
        dic = h["data"][:]
    out = []
    with h5py.File(raw / "Process_data.nc") as h:
        for g in sorted(h):
            names = [(x.decode() if isinstance(x, bytes) else str(x)).removeprefix(r3.PREFIX) for x in h[g]["feature"][:]]
            d = pd.DataFrame(r3.decode(h[g]["data"][:], dic), columns=names)
            out.append(attempts(d).assign(day=g[4:14].replace("_", "-"), wafer=int(g[-2:])))
    return pd.concat(out, ignore_index=True)


def held_out_rmse(d: pd.DataFrame, columns: list[str], target: str):
    """로트를 하나씩 빼고 최소제곱으로 예측한 오차."""
    e = np.empty(len(d))
    for lot in d.day.unique():
        t = (d.day == lot).to_numpy()
        X = np.column_stack([np.ones(len(d)), d[columns]])
        beta = np.linalg.lstsq(X[~t], d[target].to_numpy()[~t], rcond=None)[0]
        e[t] = X[t] @ beta - d[target].to_numpy()[t]
    return e


def main(raw: Path = r3.RAW, out: Path = OUT):
    out.mkdir(parents=True, exist_ok=True)
    a = load_attempts(raw)
    by = a.groupby("attempt").agg(tries=("ok", "size"), success=("ok", "sum"), gas=("gas_at_start", lambda s: "/".join(sorted(set(s)))),
                                  pressure_before=("pressure_before", "median"), max_seconds_to_light=("seconds_to_light", "max")).reset_index()
    by["success_rate"] = by.success / by.tries
    w = a.groupby(["day", "wafer"]).agg(failed=("ok", lambda s: int((~s).sum()))).reset_index()
    ig = pd.read_csv(ROOT / "analysis/output/b06/time_control/ignition.csv")
    depth = pd.read_csv(ROOT / "analysis/output/e2/wafers.csv")
    depth["day"], depth["wafer"] = depth.experiment_key.str[:10], depth.experiment_key.str[-2:].astype(int)
    d = w.merge(ig, on=["day", "wafer"]).merge(depth, on=["day", "wafer"])
    d["log_wafer"] = np.log(d.wafer)
    cost = w.merge(ig, on=["day", "wafer"]).groupby("failed").agg(wafers=("etch_s", "size"), etch_s=("etch_s", "mean")).reset_index()
    pos, rows, err = ["wafer", "log_wafer"], [], {}
    for target in ("si_etch_raw_um", "si_etch_fixed_um"):
        for name, cols in (("순번만", pos), ("순번 + 점화 실패 횟수(논문 입력)", [*pos, "failed"]), ("순번 + 실제 식각 시간(제안)", [*pos, "etch_s"])):
            e = held_out_rmse(d, cols, target)
            err[target, name] = e
            rows.append({"target": target, "model": name, "wafers": len(d), "rmse_um": np.sqrt((e ** 2).mean()), "mae_um": np.abs(e).mean()})
    rng, lots, cmp = np.random.default_rng(0), d.day.unique(), []
    for target in ("si_etch_raw_um", "si_etch_fixed_um"):
        diff = pd.Series(np.abs(err[target, "순번 + 실제 식각 시간(제안)"]) - np.abs(err[target, "순번 + 점화 실패 횟수(논문 입력)"])).groupby(d.day.to_numpy())
        s, n = diff.sum(), diff.size()
        boot = [s[p].sum() / n[p].sum() for p in (rng.choice(lots, len(lots)) for _ in range(4000))]
        cmp.append({"target": target, "mae_change_um": s.sum() / n.sum(), "low": np.quantile(boot, .025), "high": np.quantile(boot, .975), "lots_better": int((diff.mean() < 0).sum()), "lots": len(lots)})
    for n, t in (("attempts", a), ("by_attempt", by), ("cost", cost), ("depth_models", pd.DataFrame(rows)), ("comparison", pd.DataFrame(cmp))):
        t.to_csv(out / f"{n}.csv", index=False, float_format="%.5g")
        if n != "attempts":
            print(t.round(4).to_string(index=False), "\n")
    return a, by


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw", type=Path, default=r3.RAW)
    p.add_argument("--out", type=Path, default=OUT)
    x = p.parse_args()
    main(x.raw, x.out)
