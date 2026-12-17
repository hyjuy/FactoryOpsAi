"""B06: 자료 특징을 먼저 파악하고(1~7번 로트만) 그 구조로 만든 작은 깊이 모델.

깊이 = 전체 평균 + 로트 수준 + 순번 곡선 + SF6 시간 x 기울기 + 잡음. 크기와 곡선의 매끄러움은 학습 로트의 주변우도로 정한다.
후보는 1~7번 로트 안의 로트 빼기로 고른다(모든 측정 조건의 RMSE 평균). 탈락한 구조 모델 두 개는 참고로만 함께 채점한다.
채택 모델(b06_depth_model의 sensors)에는 학습 로트 안의 오차로 90% 예측 범위를 붙인다. 8~10번 로트 23장은 앞선 작업에서 이미 본 자료라 처음 보는 시험이 아니다.
"""
import argparse
import itertools
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_depth_model as b06  # noqa: E402
from experiments.b06_improve import PAPER, TRAIN_LOTS, interval, load, rmse  # noqa: E402

TARGET, TIME = b06.TARGET, "Sf6Seconds"
SENSORS = [c for c in b06.BASE if c not in ("wafer", *b06.TIMES)]
MATCHING = ["PlatenRFTuningCapacitor", "PlatenRFLoadCapacitor", "reflected_deposition"]   # RF 정합: 챔버와 플라스마 상태에 따라 변한다
# 입력 묶음. 묶음마다 효과 크기를 따로 정한다. old는 모든 입력을 한 묶음으로 똑같이 누른다
INPUTS = {"sf6": [[TIME]], "sf6_reflected": [[TIME, "reflected_deposition"]], "old": [[c for c in b06.BASE if c != "wafer"]],
          "sf6+matching": [[TIME], MATCHING], "sf6+sensors": [[TIME], SENSORS]}   # 뒤의 둘은 앞 셋의 1~7번 로트 결과를 본 뒤 추가했다
CURVES = ("line", "smooth", "each")     # 직선, 매끄러운 곡선, 순번마다 따로
CANDIDATES = list(itertools.product(INPUTS, CURVES))
CONDITIONS = ("none", "first1", "first2", "first3", "all", "delayed")
SEEDS = range(5)
LEVEL = 0.9
EXPLORED = [c for c in dict.fromkeys([*b06.BASE, "lead_in_s", *b06.RATIO, "deposition_s", "breakthrough_s", "main_etch_s", "f_main", "c2_f_deposition",
                                      "c2_share_deposition", "f703_f685_main", "vpp_breakthrough", "vpp_main", "load_cap_main", "reflected_deposition"]) if c != "wafer"]
LOG_COLUMNS = [*b06.BASE[1:], "lead_in_s"]   # 이상 규칙은 장비 기록만 본다
UNUSUAL_SD, STOP_S = 5.0, 300.0


class Depth:
    def __init__(self, train, inputs, curve):
        self.groups, self.curve = INPUTS[inputs], curve
        self.scale = {c: (train[c].mean(), train[c].std(ddof=0) or 1.0) for g in self.groups for c in g}
        self.center = train[TARGET].mean()
        r = train[TARGET].to_numpy() - self.center

        def loss(theta):
            L = np.linalg.cholesky(np.eye(len(r)) + self.kernel(train, train, theta))
            return len(r) / 2 * np.log((np.linalg.solve(L, r) ** 2).mean()) + np.log(np.diag(L)).sum()
        box = [(0, 2)] + [(-8, 10)] * (2 + len(self.groups))      # 곡선 길이(1~7.4장), 로트·순번·입력 묶음별 크기
        fits = [minimize(loss, [1.0] + [s] * (len(box) - 1), method="L-BFGS-B", bounds=box) for s in (0.0, 3.0)]
        self.theta = min(fits, key=lambda o: o.fun).x
        self.noise = r @ np.linalg.solve(np.eye(len(r)) + self.kernel(train, train, self.theta), r) / len(r)

    def kernel(self, a, b, theta):
        p, q = (d.wafer.to_numpy(float) for d in (a, b))
        gap = p[:, None] - q
        shape = {"line": np.outer(p - 5.5, q - 5.5) / 8.25, "smooth": np.exp(-gap ** 2 / 2 / np.exp(2 * theta[0])), "each": (gap == 0) * 1.0}[self.curve]
        total = np.exp(theta[1]) * (a.lot.to_numpy()[:, None] == b.lot.to_numpy()) + np.exp(theta[2]) * shape
        for size, group in zip(np.exp(theta[3:]), self.groups):
            x, z = (np.column_stack([(d[c].to_numpy(float) - self.scale[c][0]) / self.scale[c][1] for c in group]) for d in (a, b))
            total = total + size * x @ z.T / len(group)
        return total

    def predict(self, seen, new):
        """seen: 실측값이 있는 웨이퍼. 예측값과 표준편차(계측·공정 잡음 포함)를 돌려준다."""
        k = self.kernel(seen, new, self.theta)
        w = np.linalg.solve(np.eye(len(seen)) + self.kernel(seen, seen, self.theta), k)
        variance = 1 + np.diag(self.kernel(new, new, self.theta)) - (k * w).sum(0)
        return self.center + w.T @ (seen[TARGET].to_numpy() - self.center), np.sqrt(self.noise * variance)


def returned(test, condition, seed=0):
    """시간순 test의 각 웨이퍼를 예측할 때 이미 돌아온 실측값 (행: 예측할 웨이퍼, 열: 실측 웨이퍼)."""
    n = np.arange(len(test))
    if condition == "none":
        return np.zeros((len(n), len(n)), bool)
    if condition.startswith("first"):
        return (n[:, None] > n) & (test.wafer.to_numpy() <= int(condition[5:]))
    delay = np.random.default_rng(seed).integers(0, 4, len(n)) if condition == "delayed" else 0
    return n[:, None] >= n + 1 + delay


def forecast(model, train, test, condition, seed=0):
    known = returned(test, condition, seed)
    out = np.empty((len(test), 2))
    for row in np.unique(known, axis=0):
        query = (known == row).all(1)
        out[query] = np.column_stack(model.predict(pd.concat([train, test[row]]), test[query]))
    return test[["day", "lot", "wafer"]].assign(seed=seed, actual_um=test[TARGET], predicted_um=out[:, 0], sd_um=out[:, 1],
                                                error_um=out[:, 0] - test[TARGET], measured_used=known.sum(1))


def seeds(condition):
    return SEEDS if condition == "delayed" else (0,)


def leave_lot(job):
    """로트 하나를 빼고 후보 하나를 모든 측정 조건에서 예측한다."""
    data, (inputs, curve), lot = job
    train, test = data[data.lot != lot], data[data.lot == lot]
    model = Depth(train, inputs, curve)
    parts = [forecast(model, train, test, c, s).assign(condition=c) for c in CONDITIONS for s in seeds(c)]
    return pd.concat(parts, ignore_index=True).assign(inputs=inputs, curve=curve)


def leave_lots(pool, data, choices):
    """후보마다 로트 빼기 예측표 하나. 로트 단위로 나눠 동시에 계산한다."""
    lots = sorted(data.lot.unique())
    parts = list(pool.map(leave_lot, [(data, c, lot) for c in choices for lot in lots]))
    return [pd.concat(parts[i:i + len(lots)], ignore_index=True) for i in range(0, len(parts), len(lots))]


def widening(runs):
    """로트 빼기 예측의 |오차|/표준편차 90% 분위수. 앞으로의 예측 범위에 곱한다."""
    return float(np.quantile((runs.error_um / runs.sd_um).abs(), LEVEL))


def adopted_range(train, test):
    """채택 모델의 예측과 90% 범위의 반폭. 반폭은 학습 로트를 하나씩 뺀 절대오차의 분위수다."""
    inner = b06.evaluate(train, ["sensors"], "lot_holdout").error_um.abs().to_numpy()
    half = np.sort(inner)[min(len(inner), int(np.ceil(LEVEL * (len(inner) + 1)))) - 1]
    _, alpha = b06.select(train, ["sensors"])
    predicted = b06.fit_predict(train, test, b06.MODELS["sensors"], alpha)
    return test[["day", "lot", "wafer"]].assign(actual_um=test[TARGET], predicted_um=predicted, error_um=predicted - test[TARGET], half_width_um=half,
                                                covered=np.abs(predicted - test[TARGET]) <= half, unusual=unusual(train, test), seed=0)


def unusual(train, test):
    """깊이를 보지 않고 장비 기록만으로 예측을 맡기지 않을 웨이퍼를 고른다."""
    z = (test[LOG_COLUMNS] - train[LOG_COLUMNS].mean()) / train[LOG_COLUMNS].std(ddof=0).replace(0, 1)
    return (z.abs() > UNUSUAL_SD).any(axis=1) | (test.idle_s > STOP_S)


def explore(data):
    """1~7번 로트의 입력마다 로트·순번을 뺀 뒤에도 깊이를 설명하는지 본다."""
    lots, y = pd.get_dummies(data.lot).to_numpy(float), data[TARGET].to_numpy()
    places, sf6 = pd.get_dummies(data.wafer).to_numpy(float), data[TIME].to_numpy() - data[TIME].median()

    def left(v, *parts):
        Z = np.column_stack(parts)
        return v - Z @ np.linalg.lstsq(Z, v, rcond=None)[0]
    corr = lambda a, b: float(np.corrcoef(a, b)[0, 1])
    same = lambda a, b: int(sum(np.sign(corr(a[data.lot == l], b[data.lot == l])) for l in data.lot.unique()))
    rows = []
    for c in EXPLORED:
        v = data[c].to_numpy(float)
        a, b = left(v, lots, places), left(y, lots, places)
        a2, b2 = left(v, lots, places, sf6), left(y, lots, places, sf6)
        rows.append({"input": c, "position_corr_within_lot": corr(left(v, lots), left(data.wafer.to_numpy(float), lots)),
                     "lot_share": float(1 - (left(v, lots) ** 2).sum() / ((v - v.mean()) ** 2).sum()), "depth_corr_after_lot_position": corr(a, b),
                     "lots_same_sign": same(a, b), "depth_corr_after_sf6_too": 0.0 if c == TIME else corr(a2, b2)})
    Z = np.column_stack([lots, places, sf6])
    slope = np.linalg.lstsq(Z, y, rcond=None)[0][-1]
    sd = lambda *p: float(np.sqrt((left(y, *p) ** 2).sum() / (len(y) - np.linalg.matrix_rank(np.column_stack(p)))))
    facts = {"wafers": len(data), "sf6_slope_um_per_s": float(slope), "mean_rate_um_per_s": float(y.mean() / data[TIME].mean()),
             "sd_after_lot_um": sd(lots), "sd_after_lot_position_um": sd(lots, places), "sd_after_lot_position_sf6_um": sd(lots, places, sf6),
             "sd_after_lot_line_sf6_um": sd(lots, data.wafer.to_numpy(float), sf6)}
    return pd.DataFrame(rows).sort_values("depth_corr_after_lot_position", key=abs, ascending=False), facts


def figure(data, slope, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": ["Malgun Gothic", "NanumGothic", "DejaVu Sans"], "axes.unicode_minus": False,
                         "axes.spines.top": False, "axes.spines.right": False})
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), sharey=True, constrained_layout=True)
    adjusted = data[TARGET] - slope * (data[TIME] - data[TIME].median())
    for ax, depth, title in ((axes[0], data[TARGET], "측정한 깊이 그대로"), (axes[1], adjusted, "SF₆ 시간 차이를 뺀 깊이")):
        for new, color in ((False, "#b5b4ae"), (True, "#2a78d6")):
            for i, (_, g) in enumerate(data[(data.lot > TRAIN_LOTS) == new].groupby("lot")):
                ax.plot(g.wafer, depth[g.index], "-o", ms=4, lw=1.5, color=color, label=("8~10번 로트 (구조를 찾을 때 안 씀)" if new else "1~7번 로트") if i == 0 else None)
        ax.set_title(title, loc="left", fontsize=11)
        ax.set_xlabel("로트 안 순번")
        ax.set_xticks(range(1, 11))
    axes[0].set_ylabel("웨이퍼 평균 깊이 (µm)")
    axes[1].legend(frameon=False, fontsize=9)
    fig.savefig(path, dpi=130)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    save = lambda frame, name: frame.to_csv(args.out / name, index=False, float_format="%.6g")
    data = load()
    dev, new = data[data.lot <= TRAIN_LOTS].reset_index(drop=True), data[data.lot > TRAIN_LOTS].reset_index(drop=True)
    inputs, facts = explore(dev)
    _, facts_new = explore(new)
    save(inputs, "inputs.csv")
    figure(data, facts["sf6_slope_um_per_s"], args.out / "structure.png")
    with ProcessPoolExecutor(args.workers) as pool:
        tried = leave_lots(pool, dev, CANDIDATES)
        table = pd.DataFrame([{"inputs": c[0], "curve": c[1], **{k: rmse(g) for k, g in t.groupby("condition", sort=False)}} for c, t in zip(CANDIDATES, tried)])
        table["average"] = table[list(CONDITIONS)].mean(axis=1)
        best = int(table.average.idxmin())
        chosen = CANDIDATES[best]
        scored = {"chosen": chosen, "step_position": ("old", "each"), "sf6_and_curve": ("sf6", "smooth")}
        wide = dict(zip(scored, leave_lots(pool, data, scored.values())))
        lots = sorted(data.lot.unique())
        ranged = list(pool.map(adopted_range, [data[data.lot != l] for l in lots], [data[data.lot == l] for l in lots]))
    save(table, "development.csv")
    scale = {c: widening(g) for c, g in tried[best].groupby("condition")}
    rows, kept = [], []
    flag_new = unusual(dev, new).to_numpy()
    flag_all = pd.concat([unusual(data[data.lot != l], data[data.lot == l]) for l in sorted(data.lot.unique())]).to_numpy()
    for label, choice in scored.items():
        model = Depth(dev, *choice)
        for c in CONDITIONS:
            runs = pd.concat([forecast(model, dev, new, c, s).assign(unusual=flag_new) for s in seeds(c)])
            low, high = interval(runs)
            later = runs[runs.wafer >= 4]
            half = scale[c] * runs.sd_um
            every = wide[label][wide[label].condition == c]
            rows.append({"model": label, "condition": c, "rmse_23_um": rmse(runs), "ci95_low": low, "ci95_high": high, "mae_23_um": runs.error_um.abs().mean(),
                         "rmse_23_from_4th_um": rmse(later), "rmse_23_without_unusual_um": rmse(runs[~runs.unusual]), "paper_um": PAPER.get(c, np.nan),
                         "coverage_23": (runs.error_um.abs() <= half).mean() if label == "chosen" else np.nan, "half_width_um": half.mean() if label == "chosen" else np.nan,
                         "rmse_88_um": rmse(every), "mae_88_um": every.error_um.abs().mean(), "rmse_88_from_4th_um": rmse(every[every.wafer >= 4])})
            kept.append(runs.assign(model=label, condition=c, half_width_um=half))
    pairs = []
    for c, label in itertools.product(CONDITIONS, list(scored)[1:]):
        both = pd.concat([w[w.condition == c].assign(error_um=w.error_um.abs()).groupby(["day", "wafer"], as_index=False).error_um.mean().assign(model=k) for k, w in wide.items()])
        pairs.append({"condition": c, **b06.compare(both, label, "chosen")})
    every = pd.concat(ranged).assign(scope="로트 빼기 88장")
    adopted = pd.concat([every, adopted_range(dev, new).assign(scope="1~7번으로 8~10번 23장")])
    gate = []
    for (scope, rule), g in itertools.chain((((s, "모두 예측"), g) for s, g in adopted.groupby("scope")), (((s, "이상 웨이퍼는 실측"), g[~g.unusual]) for s, g in adopted.groupby("scope"))):
        gate.append({"scope": scope, "rule": rule, "predicted_wafers": len(g), "rmse_um": rmse(g), "mae_um": g.error_um.abs().mean(), "max_um": g.error_um.abs().max(),
                     "half_width_um": g.half_width_um.mean(), "coverage": g.covered.mean()})
    save(adopted.drop(columns="seed"), "adopted_with_range.csv"), save(pd.DataFrame(gate), "adopted_summary.csv")
    summary = pd.DataFrame(rows)
    save(summary, "summary.csv"), save(pd.concat(kept), "predictions_23.csv"), save(pd.DataFrame(pairs), "comparison_88.csv")
    save(pd.concat([w.assign(model=k) for k, w in wide.items()])[["model", "condition", "seed", "day", "wafer", "actual_um", "predicted_um", "sd_um", "measured_used"]], "predictions_88.csv")
    model = Depth(dev, *chosen)
    facts = {"lots_1_7": facts, "lots_8_10": facts_new, "chosen": chosen, "widening": scale,
             "noise_sd_um": float(np.sqrt(model.noise)), "lot_sd_um": float(np.sqrt(model.noise * np.exp(model.theta[1]))),
             "unusual": data[["day", "wafer"]][flag_all].values.tolist(), "unusual_23": new[["day", "wafer"]][flag_new].values.tolist()}
    (args.out / "facts.json").write_text(json.dumps(facts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(inputs.round(2).head(12).to_string(index=False), table.round(3).to_string(index=False), summary.round(3).to_string(index=False),
          pd.DataFrame(pairs).round(3).to_string(index=False), pd.DataFrame(gate).round(3).to_string(index=False), json.dumps(facts, ensure_ascii=False), sep="\n\n")


if __name__ == "__main__":
    main()
