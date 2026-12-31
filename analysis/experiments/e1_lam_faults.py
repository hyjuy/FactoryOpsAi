"""E1 · LAM 9600 금속 식각 고장 검출: He & Wang (ACC 2008) 재현과 비교.

자료: Eigenvector metal etch, analysis/output/raw/metal-etch/MACHINE_Data.mat
실행: python analysis/experiments/e1_lam_faults.py   (약 1분)

주 후보(채점 전에 고정): 단계(4, 5)별 평균·표준편차를 같은 실험의 정상 웨이퍼 평균에서 뺀 뒤 kNN(k=3).
나머지 변형은 무엇이 효과를 냈는지 보기 위한 분해 실험이다.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.io import loadmat

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "analysis/output/raw/metal-etch"
OUT = ROOT / "analysis/output/e1"
K, N_PC, Q, N_VALID, SPLITS = 3, 3, 0.95, 11, 200
PAPER = {"MPCA (SPE 또는 T2)": 13, "FD-kNN": 16, "PC-kNN": 16}


def load(raw: Path = RAW):
    m = loadmat(raw / "MACHINE_Data.mat", squeeze_me=True, struct_as_record=False)["LAMDATA"]
    names = [str(v).strip() for v in m.variables][2:]
    rows = []
    for wafers, labels, faults in ((m.calibration, m.calib_names, None), (m.test, m.test_names, m.fault_names)):
        for i, (w, label) in enumerate(zip(wafers, labels)):
            if min((w[:, 1] == s).sum() for s in (4, 5)) < 10:  # 논문처럼 기록이 빠진 2장을 뺀다
                continue
            rows.append({"name": str(label).strip()[:5], "lot": str(label)[1:3],
                         "fault": "" if faults is None else str(faults[i]).strip(), "x": w})
    return rows, names


def raw_features(rows) -> np.ndarray:
    """논문 전처리: 앞 5점을 버리고 85점을 남겨 펼친다."""
    return np.array([r["x"][5:90, 2:].ravel() for r in rows])


def step_features(rows) -> np.ndarray:
    return np.array([np.concatenate([f(r["x"][r["x"][:, 1] == s][2:, 2:], axis=0) for s in (4, 5) for f in (np.mean, np.std)])
                     for r in rows])


def center(X, lots, train):
    """같은 실험의 학습용 정상 웨이퍼 평균을 뺀다. 고장·검증 웨이퍼는 평균에 넣지 않는다."""
    X = X.copy()
    for lot in np.unique(lots):
        X[lots == lot] -= X[train & (lots == lot)].mean(axis=0)
    return X


def scale(X, train):
    sd = X[train].std(axis=0, ddof=1)
    keep = sd > 1e-9
    return (X[:, keep] - X[train][:, keep].mean(axis=0)) / sd[keep]


def knn(Z, train, k=K):
    T = Z[train]
    d = ((Z ** 2).sum(1)[:, None] + (T ** 2).sum(1)[None] - 2 * Z @ T.T).clip(min=0)
    d[np.flatnonzero(train), np.arange(len(T))] = np.inf  # 자기 자신 제외
    return np.sort(d, axis=1)[:, :k].sum(axis=1)


def pca(Z, train, n=N_PC):
    _, s, vt = np.linalg.svd(Z[train], full_matrices=False)
    t = Z @ vt[:n].T
    return t, (t ** 2 / (s[:n] ** 2 / (train.sum() - 1))).sum(1), ((Z - t @ vt[:n]) ** 2).sum(1)


def flags(stat, train):
    return stat > np.quantile(stat[train], Q)


def run(rows, names, splits=SPLITS, seed=0):
    lots = np.array([r["lot"] for r in rows])
    fault = np.array([r["fault"] != "" for r in rows])
    U, S = raw_features(rows), step_features(rows)
    rng = np.random.default_rng(seed)
    hits, false = {}, {}
    for _ in range(splits):
        valid = np.zeros(len(rows), bool)
        valid[rng.choice(np.flatnonzero(~fault), N_VALID, replace=False)] = True
        train = ~fault & ~valid
        Zu, Zs = scale(U, train), scale(S, train)
        Zuc, Zsc = scale(center(U, lots, train), train), scale(center(S, lots, train), train)
        t, t2, spe = pca(Zu, train)
        res = {"MPCA (SPE 또는 T2)": flags(spe, train) | flags(t2, train),
               "FD-kNN": flags(knn(Zu, train), train),
               "PC-kNN": flags(knn(t, train), train),
               "분해: 펼친 자료 + 실험별 보정": flags(knn(Zuc, train), train),
               "분해: 단계 요약만": flags(knn(Zs, train), train),
               "주 후보: 단계 요약 + 실험별 보정": flags(knn(Zsc, train), train)}
        for k, f in res.items():
            hits.setdefault(k, []).append(f[fault])
            false.setdefault(k, []).append(f[valid].mean())
    fault_names = [r["fault"] for r in rows if r["fault"]]
    summary = pd.DataFrame([{"method": k, "paper_detected": PAPER.get(k), "detected_mean": np.sum(h, axis=1).mean(),
                             "detected_p5": np.quantile(np.sum(h, axis=1), .05), "detected_p95": np.quantile(np.sum(h, axis=1), .95),
                             "false_alarm": np.mean(false[k])} for k, h in hits.items()])
    detail = pd.DataFrame({k: np.mean(h, axis=0) for k, h in hits.items()}).assign(
        wafer=[r["name"] for r in rows if r["fault"]], fault=fault_names)
    return summary, detail


def causal_center(X, rows, window=10, least=5):
    """실시간 조건: 같은 실험에서 먼저 처리한 정상 웨이퍼(최대 10장) 평균만 뺀다. 5장이 안 모이면 판정하지 않는다."""
    out = np.full_like(X, np.nan)
    num = np.array([int(r["name"][1:]) for r in rows])
    normal = np.array([r["fault"] == "" for r in rows])
    for i, r in enumerate(rows):
        past = np.flatnonzero(normal & (num < num[i]) & (num // 100 == num[i] // 100))
        past = past[np.argsort(num[past])][-window:]
        if len(past) >= least:
            out[i] = X[i] - X[past].mean(axis=0)
    return out


def equal_false_alarm(rows, reps=20, folds=10, seed=1):
    """헛경보율을 똑같이 맞춘 비교. 정상 웨이퍼는 학습에서 빠졌을 때의 점수만 쓴다."""
    lots = np.array([r["lot"] for r in rows])
    fault = np.array([r["fault"] != "" for r in rows])
    U, S = raw_features(rows), step_features(rows)
    C = causal_center(S, rows)
    ready = ~np.isnan(C[:, 0])  # 모든 방법을 같은 웨이퍼로 채점한다
    normal = np.flatnonzero(~fault & ready)
    rng, out = np.random.default_rng(seed), []
    for rep in range(reps):
        parts = np.array_split(rng.permutation(normal), folds)
        sc = {k: np.zeros(len(rows)) for k in ("FD-kNN", "PC-kNN", "주 후보: 단계 요약 + 실험별 보정", "주 후보, 실시간 조건")}
        for p in parts:
            train = ~fault & ready
            train[p] = False
            Zu = scale(U, train)
            for k, Z in zip(sc, (Zu, pca(Zu, train)[0], scale(center(S, lots, train), train), scale(np.where(ready[:, None], C, 0), train))):
                s = knn(Z, train)
                s = s / np.median(s[train])
                sc[k][p] = s[p]
                sc[k][fault] += s[fault] / folds
        for k, s in sc.items():
            auc = (s[fault][:, None] > s[normal][None]).mean()
            for fa in (0.01, 0.05, 0.10):
                out.append({"rep": rep, "method": k, "false_alarm": fa, "auc": auc,
                            "detected": int((s[fault] > np.quantile(s[normal], 1 - fa)).sum())})
    return pd.DataFrame(out).groupby(["method", "false_alarm"], sort=False).agg(
        mean=("detected", "mean"), min=("detected", "min"), max=("detected", "max"), auc=("auc", "mean")).reset_index()


def main(raw: Path = RAW, out: Path = OUT):
    out.mkdir(parents=True, exist_ok=True)
    rows, names = load(raw)
    summary, detail = run(rows, names)
    equal = equal_false_alarm(rows)
    for n, d in (("summary", summary), ("by_fault", detail), ("equal_false_alarm", equal)):
        d.to_csv(out / f"{n}.csv", index=False, float_format="%.4g")
        print(d.to_string(index=False), "\n")
    return summary, detail, equal


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw", type=Path, default=RAW)
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args()
    main(a.raw, a.out)
