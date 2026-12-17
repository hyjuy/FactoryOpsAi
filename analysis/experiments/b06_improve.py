"""B06 모델 개선. MIT 논문(arXiv 2612.06659 표 1)의 수치는 고정 목표로만 쓴다.

채점 조건은 논문과 같다: 1~7번 로트 65장으로 준비, 8~10번 로트 23장의 웨이퍼 평균 깊이 RMSE.
후보는 1~7번 로트 안의 로트 빼기로만 고르고, 23장은 고른 모델과 기존 모델만 채점한다.

모델은 가우시안 과정 하나다: 깊이 = 입력의 선형 효과 + (선택) 부드러운 비선형 효과 + 로트 효과 + (선택) 로트 안에서 서서히 변하는 효과 + 잡음.
각 효과의 크기는 학습 로트의 주변우도로 정한다.

1차 시도(입력 제한·평균 없음)는 23장에서 실패했다(round1_summary.csv). 그 원인을 보고 입력 범위 제한과 상위 5개 평균을 더한 것이 2차다.
따라서 2차의 23장 수치는 처음 보는 시험이 아니다.
"""
import argparse
import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_depth_model as b06  # noqa: E402
from experiments.b06_mit_reproduction import PHYSICS  # noqa: E402

TRAIN_LOTS = 7
PAPER = {"none": 0.112, "all": 0.077, "delayed": 0.087}   # 갱신 없는 가우시안 과정, 이력+특징 12개 (지연 없음 / 0~3장)
PHASES = ["deposition_s", "breakthrough_s", "main_etch_s"]
START = ["first_wafer", "lead_in_s"]
FEATURES = {"base": b06.BASE, "base_start": [*b06.BASE, *START], "times": ["wafer", *b06.TIMES], "times_start": ["wafer", *b06.TIMES, *START],
            "phases_start": ["wafer", *PHASES, *START], "base_physics": [*b06.BASE, *START, *PHYSICS]}
CANDIDATES = list(itertools.product(FEATURES, (False, True), (False, True), (False, True)))   # 입력, 비선형, 로트 안 변화, 범위 제한
CURRENT = ("base", False, False, False)
TOP = 5
UNUSUAL_SD = 5.0   # 입력 하나라도 학습 평균에서 이만큼 벗어나면 예측하지 않고 실측한다
CONDITIONS = ("none", "all", "delayed")
SEEDS = range(5)


def blocks(A, B, curved, drift):
    """효과별 공분산(크기 1). A, B: (표준화한 입력, 로트, 로트 안 순번)."""
    (x, lot, pos), (z, lot2, pos2) = A, B
    same = (lot[:, None] == lot2).astype(float)
    out = [x @ z.T / x.shape[1], same]
    if curved:
        out.append(np.exp(-((x[:, None] - z[None]) ** 2).mean(-1) / 2))
    if drift:
        out.append(same * np.exp(-np.abs(pos[:, None] - pos2) / 3))
    return out


def fit(train, columns, curved, drift, limit):
    """효과 크기(잡음 분산 단위)를 학습 자료의 주변우도로 정한다."""
    mu, sd = train[columns].mean().to_numpy(), train[columns].std(ddof=0).to_numpy().copy()
    sd[sd < 1e-9] = 1.0
    low, high = (train[columns].min().to_numpy(), train[columns].max().to_numpy()) if limit else (-np.inf, np.inf)
    pack = lambda d: ((np.clip(d[columns].to_numpy(float), low, high) - mu) / sd, d.lot.to_numpy(), d.wafer.to_numpy(float))
    A = pack(train)
    K, y = blocks(A, A, curved, drift), train[b06.TARGET].to_numpy()
    r = y - y.mean()

    def loss(theta):
        L = np.linalg.cholesky(np.eye(len(y)) + sum(np.exp(t) * k for t, k in zip(theta, K)))
        return len(y) / 2 * np.log((np.linalg.solve(L, r) ** 2).mean()) + np.log(np.diag(L)).sum()
    best = min((minimize(loss, np.full(len(K), s), method="L-BFGS-B", bounds=[(-8, 10)] * len(K)) for s in (0.0, 3.0)), key=lambda o: o.fun)
    return pack, np.exp(best.x), y.mean()


def predict(model, seen, new, curved, drift):
    pack, size, center = model
    A, B = pack(seen), pack(new)
    K = np.eye(len(seen)) + sum(v * k for v, k in zip(size, blocks(A, A, curved, drift)))
    k = sum(v * b for v, b in zip(size, blocks(A, B, curved, drift)))
    return center + k.T @ np.linalg.solve(K, seen[b06.TARGET].to_numpy() - center)


def online(model, train, test, curved, drift, condition, seed=0):
    """test는 시간순. 웨이퍼마다 그때까지 돌아온 실측값만 더한다."""
    if condition == "none":
        return predict(model, train, test, curved, drift)
    delay = np.random.default_rng(seed).integers(0, 4, len(test)) if condition == "delayed" else np.zeros(len(test), int)
    back = np.arange(len(test)) + 1 + delay
    return np.array([predict(model, pd.concat([train, test[back <= n]]), test.iloc[[n]], curved, drift)[0] for n in range(len(test))])


def develop(job):
    """1~7번 로트 안에서 한 로트씩 빼고 후보 하나의 RMSE를 잰다."""
    data, (name, curved, drift, limit) = job
    if data.lot.max() > TRAIN_LOTS:
        raise ValueError("개발 자료에 채점 로트가 들어 있다")
    errors = {c: [] for c in CONDITIONS}
    for lot in sorted(data.lot.unique()):
        train, test = data[data.lot != lot], data[data.lot == lot]
        model = fit(train, FEATURES[name], curved, drift, limit)
        for c in CONDITIONS:
            for seed in SEEDS if c == "delayed" else (0,):
                errors[c].append(online(model, train, test, curved, drift, c, seed) - test[b06.TARGET].to_numpy())
    return {c: np.concatenate(e) for c, e in errors.items()}


def confirm(job):
    """고른 모델을 바꾸지 않고 88장 전체를 로트 하나씩 빼며 예측한다 (확인용. 모델 선택에 쓰지 않는다)."""
    data, (name, curved, drift, limit), condition = job
    out = []
    for lot in sorted(data.lot.unique()):
        train, test = data[data.lot != lot], data[data.lot == lot]
        out.append(test[["day", "wafer"]].assign(error_um=online(fit(train, FEATURES[name], curved, drift, limit), train, test, curved, drift, condition)
                                                 - test[b06.TARGET]))
    return pd.concat(out)


def final(data, choice, condition):
    name, curved, drift, limit = choice
    train, test = data[data.lot <= TRAIN_LOTS], data[data.lot > TRAIN_LOTS]
    model = fit(train, FEATURES[name], curved, drift, limit)
    runs = [test[["day", "lot", "wafer"]].assign(seed=s, error_um=online(model, train, test, curved, drift, condition, s) - test[b06.TARGET])
            for s in (SEEDS if condition == "delayed" else (0,))]
    return pd.concat(runs)


def unusual(train, test, columns=tuple(dict.fromkeys(FEATURES["base_physics"]))):
    """입력만 보고 평소와 다른 웨이퍼를 고른다. 깊이는 쓰지 않는다."""
    columns = list(columns)
    sd = train[columns].std(ddof=0).replace(0, 1)
    return (((test[columns] - train[columns].mean()) / sd).abs() > UNUSUAL_SD).any(axis=1)


def rmse(runs):
    return runs.groupby("seed").error_um.apply(lambda e: np.sqrt((e ** 2).mean())).mean()


def interval(runs, trials=4000):
    """웨이퍼를 다시 뽑은 RMSE 95% 구간. 로트가 3개뿐이라 실제 불확실성은 이보다 크다."""
    square = runs.assign(square=runs.error_um ** 2).groupby(["lot", "wafer"]).square.mean().to_numpy()
    pick = np.random.default_rng(0).integers(0, len(square), (trials, len(square)))
    return np.percentile(np.sqrt(square[pick].mean(1)), [2.5, 97.5])


def load():
    out = b06.OUTPUT / "b06"
    data = b06.prepare(pd.read_csv(b06.OUTPUT / "r3_fdc" / "wafer_fdc_features.csv"), pd.read_csv(b06.OUTPUT / "b02" / "line_oes_features_96.csv"),
                       pd.read_csv(out / "oes_quality.csv"))
    for path in (out / "online" / "tool_history.csv", out / "mit" / "phase_features.csv"):
        table = pd.read_csv(path)
        data = data.merge(table[["day", "wafer", *(c for c in table if c not in data)]], on=["day", "wafer"], validate="1:1")
    return data.sort_values(["day", "wafer"], ignore_index=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=7)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    data = load()
    dev = data[data.lot <= TRAIN_LOTS].reset_index(drop=True)
    with ProcessPoolExecutor(args.workers) as pool:
        errors_dev = list(pool.map(develop, [(dev, c) for c in CANDIDATES]))
    size = lambda e: np.sqrt((e ** 2).mean())
    table = pd.DataFrame([dict(zip(("features", "curved", "drift", "limit"), c)) | {k: size(e[k]) for k in CONDITIONS} for c, e in zip(CANDIDATES, errors_dev)])
    table.to_csv(args.out / "development.csv", index=False, float_format="%.6g")
    flagged = pd.concat([data[data.lot == l][unusual(dev[dev.lot != l], data[data.lot == l])] for l in range(1, TRAIN_LOTS + 1)]
                        + [data[data.lot > TRAIN_LOTS][unusual(dev, data[data.lot > TRAIN_LOTS])]])
    flagged[["day", "lot", "wafer"]].to_csv(args.out / "unusual_wafers.csv", index=False)
    rows, errors = [], []
    for condition in CONDITIONS:
        order = list(np.argsort(table[condition].to_numpy()))
        groups = {"현재 모델": [CANDIDATES.index(CURRENT)], "1~7번 로트 최고 1개": order[:1], f"상위 {TOP}개 평균": order[:TOP]}
        for label, members in groups.items():
            parts = [final(data, CANDIDATES[i], condition) for i in members]
            runs = parts[0].assign(error_um=np.mean([p.error_um.to_numpy() for p in parts], axis=0))
            low, high = interval(runs)
            usual = runs.merge(flagged[["day", "wafer"]], on=["day", "wafer"], how="left", indicator=True).query("_merge == 'left_only'")
            rows.append({"condition": condition, "model": label, "members": "; ".join("/".join(map(str, CANDIDATES[i])) for i in members),
                         "development_rmse_um": size(np.mean([errors_dev[i][condition] for i in members], axis=0)), "wafers": runs.groupby("seed").size().iloc[0],
                         "rmse_um": rmse(runs), "ci95_low": low, "ci95_high": high, "mae_um": runs.error_um.abs().mean(),
                         "predicted_wafers_with_rule": usual.groupby("seed").size().iloc[0], "rmse_with_rule_um": rmse(usual), "paper_rmse_um": PAPER[condition]})
            errors.append(runs.assign(condition=condition, model=label))
    wide = []
    with ProcessPoolExecutor(args.workers) as pool:
        for condition in ("none", "all"):
            members = np.argsort(table[condition].to_numpy())[:TOP]
            parts = list(pool.map(confirm, [(data, c, condition) for c in (CURRENT, *(CANDIDATES[i] for i in members))]))
            new = parts[1].assign(error_um=np.mean([p.error_um.to_numpy() for p in parts[1:]], axis=0))
            both = pd.concat([parts[0].assign(model="current"), new.assign(model="average")])
            wide.append({"condition": condition, "wafers": len(new), "current_rmse_um": size(parts[0].error_um), "average_rmse_um": size(new.error_um),
                         "current_mae_um": parts[0].error_um.abs().mean(), "average_mae_um": new.error_um.abs().mean(), **b06.compare(both, "average", "current")})
    pd.DataFrame(wide).to_csv(args.out / "all_lots_check.csv", index=False, float_format="%.6g")
    print(pd.DataFrame(wide).round(3).to_string(index=False))
    summary = pd.DataFrame(rows)
    summary.to_csv(args.out / "summary.csv", index=False, float_format="%.6g")
    pd.concat(errors).to_csv(args.out / "errors.csv", index=False, float_format="%.6g")
    print(summary.round(3).drop(columns="members").to_string(index=False), flagged[["day", "wafer"]].to_string(), sep="\n")
    print(summary.members.to_string())


if __name__ == "__main__":
    main()
