"""E2 · 89점 산화막 측정의 두께 튐: 찾기, 고치기, 당일 9점 측정으로 확인하기.

실행: python analysis/experiments/e2_gauge_jump.py   (약 10초)
기준: 자료 배포자의 처리(맞춤에 실패한 빈 값만 주변 값으로 채움, Readme 2.3.2).
9점 측정은 채점에만 쓴다. 찾기와 고치기에는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "analysis/output/raw/bosch-etch"
OUT = ROOT / "analysis/output/e2"
REF_DAYS = ("2024-07-02", "2024-07-05")  # 두 계측이 전 지점에서 일치한 로트
JUMP_UM = 0.10    # 정상 흔들림(약 0.01)과 튐(약 0.2)의 중간. 9점 값을 보지 않아도 두 무리가 갈린다
TRUTH_UM = 0.02   # 채점용: 9점과 이만큼 다르면 틀린 측정으로 본다


def load(raw: Path = RAW):
    a = pd.read_csv(raw / "Si_Oxide_etch_89_points.csv")
    b = pd.read_csv(raw / "Si_Oxide_etch_9_points.csv").dropna(subset=["experiment_key"])
    for d in (a, b):
        d["day"] = d.experiment_key.str[:10]
    return a, b


def repair(a: pd.DataFrame) -> pd.DataFrame:
    """지점별 정상 두께 지도와 비교해 튄 값을 찾고, 지도 + 그 웨이퍼의 정상 지점 차이로 바꾼다."""
    ref = a[a.day.isin(REF_DAYS)].groupby(["X", "Y"]).postox_thickness.median().rename("ref_um")
    z = a.join(ref, on=["X", "Y"])
    dev = z.postox_thickness - z.ref_um
    z["jump"] = dev < -JUMP_UM
    shift = dev.where(~z.jump).groupby(z.experiment_key).transform("median")
    z["postox_fixed"] = z.postox_thickness.where(~z.jump, z.ref_um + shift)
    z["postox_idw"] = z.postox_thickness
    for _, g in z.groupby("experiment_key"):
        if g.jump.any():
            bad, good = g[g.jump], g[~g.jump]
            w = 1 / ((bad.X.to_numpy()[:, None] - good.X.to_numpy()) ** 2 + (bad.Y.to_numpy()[:, None] - good.Y.to_numpy()) ** 2)
            z.loc[bad.index, "postox_idw"] = (w * good.postox_thickness.to_numpy()).sum(1) / w.sum(1)
    z["oxide_fixed"] = z.preox_thickness - z.postox_fixed
    z["si_fixed"] = z.stepheight - z.postox_fixed
    return z


def score(z: pd.DataFrame, b: pd.DataFrame):
    m = z.merge(b[["experiment_key", "X", "Y", "loc_id", "postox_thickness"]].rename(columns={"postox_thickness": "truth"}),
                on=["experiment_key", "X", "Y"])
    m = m[~m.day.isin(REF_DAYS)]  # 지도를 만든 로트는 채점하지 않는다
    wrong = (m.postox_thickness - m.truth).abs() > TRUTH_UM
    err = lambda c, s=slice(None): float(np.sqrt(((m[c] - m.truth)[s] ** 2).mean()))
    rows = [{"method": n, "rmse_all_um": err(c), "rmse_wrong_points_um": err(c, wrong), "mean_error_um": float((m[c] - m.truth).mean())}
            for n, c in (("배포 자료 그대로", "postox_thickness"), ("튄 값을 주변 값으로 다시 채움(IDW)", "postox_idw"), ("두께 지도로 고침(제안)", "postox_fixed"))]
    found = {"points": len(m), "wrong": int(wrong.sum()), "found": int((wrong & m.jump).sum()), "false_flags": int((~wrong & m.jump).sum())}
    return pd.DataFrame(rows), found, m


def main(raw: Path = RAW, out: Path = OUT):
    out.mkdir(parents=True, exist_ok=True)
    a, b = load(raw)
    z = repair(a)
    table, found, _ = score(z, b)
    late = z[~z.day.isin(REF_DAYS)]
    by_thickness = late.groupby(pd.cut(late.ref_um, np.arange(.28, .601, .02)), observed=True).jump.agg(points="size", jump_share="mean").reset_index()
    g = z.groupby("day")
    lots = pd.DataFrame({"jump_share": g.jump.mean(), "selectivity_89_raw": g.si_etch.mean() / g.oxide_etch.mean(),
                         "selectivity_89_fixed": g.si_fixed.mean() / g.oxide_fixed.mean(),
                         "si_etch_shift_um": g.si_fixed.mean() - g.si_etch.mean()}).reset_index()
    w = z.groupby("experiment_key")
    wafers = pd.DataFrame({"jump_points": w.jump.sum(), "si_etch_raw_um": w.si_etch.mean(), "si_etch_fixed_um": w.si_fixed.mean(),
                           "oxide_etch_raw_um": w.oxide_etch.mean(), "oxide_etch_fixed_um": w.oxide_fixed.mean()}).reset_index()
    for n, d in (("score", table), ("by_thickness", by_thickness), ("lots", lots), ("wafers", wafers)):
        d.to_csv(out / f"{n}.csv", index=False, float_format="%.5g")
    print(found, table.round(4).to_string(index=False), by_thickness.round(3).to_string(index=False), lots.round(3).to_string(index=False), sep="\n\n")
    return table, found, wafers


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw", type=Path, default=RAW)
    p.add_argument("--out", type=Path, default=OUT)
    x = p.parse_args()
    main(x.raw, x.out)
