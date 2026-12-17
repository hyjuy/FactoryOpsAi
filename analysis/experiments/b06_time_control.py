"""B06: SF6 시간을 보정하면 웨이퍼 간 깊이 편차가 얼마나 줄지 보는 모의실험. 실제 장비에서 시간을 바꾼 결과가 아니다.

가상 깊이 = 실측 깊이 + 진짜 효과(µm/초) x (바꾼 시간 - 실제 시간). 실측에 든 다른 편차는 그대로 남긴다.
보정량은 시험 로트를 빼고 배운 모델(순번 곡선 + SF6 시간)로 정하고, 진짜 효과는 배운 값과 다르게도 바꿔 본다.
보정 방법은 결과를 보기 전에 정했고 결과로 고르지 않는다.
"""
import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_depth_model as b06  # noqa: E402
from experiments import r3_fdc_bosch as r3  # noqa: E402
from experiments.b06_improve import TRAIN_LOTS, load, rmse  # noqa: E402
from experiments.b06_structure import TARGET, TIME, Depth, returned, seeds  # noqa: E402

GOAL_UM, TOLERANCE_UM = 43.7, 0.2     # 가상의 목표와 허용 폭. 자료에 규격은 없다
STEP_S, CYCLE_S = 0.2, 4.4            # 기록 간격, 한 바퀴의 SF6 시간
# 이름: (보정 방식, 예측할 때 이미 돌아온 실측)
POLICIES = {"none": (None, "none"), "equal_time": ("equal", "none"), "recipe": ("plan", "none"), "recipe_observed_range": ("clip", "none"),
            "recipe_whole_cycles": ("cycle", "none"), "recipe_delayed": ("plan", "delayed"), "recipe_measured": ("plan", "all"), "end_prediction": ("end", "none")}
NAMES = {"none": "보정 없음 (실측)", "equal_time": "시작 손실만 채움", "recipe": "손실 + 순번별 시간", "recipe_measured": "손실 + 순번 + 앞 웨이퍼 실측"}
EFFECTS = (0.0, 0.08, 0.102, 0.114, 0.125)      # 효과 없음, 약함, 평균 식각 속도, 88장 추정값, 추정 구간의 위쪽
MAIN = 0.114


def slope(data):
    """로트와 순번이 같을 때 SF6 1초당 깊이 변화."""
    Z = np.column_stack([pd.get_dummies(data.lot).to_numpy(float), pd.get_dummies(data.wafer).to_numpy(float), data[TIME] - data[TIME].median()])
    return float(np.linalg.lstsq(Z, data[TARGET].to_numpy(), rcond=None)[0][-1])


def control(model, train, test, policy, effect, seed=0, final=None):
    """시험 로트를 처리 순서대로 보정한다. final은 끝나기 직전 예측(실제 시간 기준)이다."""
    how, condition = POLICIES[policy]
    usual, low, high = train[TIME].median(), train[TIME].min(), train[TIME].max()
    known, done = returned(test, condition, seed), test.reset_index(drop=True).copy()
    two = pd.concat([train.iloc[[0]]] * 2).assign(**{TIME: [usual, usual + 1]})
    gain = float(np.diff(model.predict(train, two)[0])[0])
    for i in range(len(done)):
        actual = done.loc[i, TIME]
        if how is None:
            break
        if how == "equal":
            time = usual
        elif how == "end":
            time = actual + (GOAL_UM - final[i]) / gain
        else:
            expected = model.predict(pd.concat([train, done[known[i]]]), done.iloc[[i]].assign(**{TIME: usual}))[0][0]
            time = usual + (GOAL_UM - expected) / gain
            if how == "clip":
                time = np.clip(time, low, high)
            elif how == "cycle":
                time = usual + CYCLE_S * round((time - usual) / CYCLE_S)
        time = round(time / STEP_S) * STEP_S
        done.loc[i, TARGET] += effect * (time - actual)
        done.loc[i, TIME] = time
    return done[["day", "lot", "wafer"]].assign(policy=policy, effect=effect, seed=seed, depth_um=done[TARGET], error_um=done[TARGET] - GOAL_UM,
                                                time_s=done[TIME], change_s=done[TIME] - test[TIME].to_numpy(), outside=~done[TIME].between(low - 1e-9, high + 1e-9), gain=gain)


def run(job):
    train, test, scope = job
    model = Depth(train, "sf6", "smooth")
    _, alpha = b06.select(train, ["sensors"])
    final = b06.fit_predict(train, test, b06.MODELS["sensors"], alpha)
    return pd.concat([control(model, train, test, p, e, s, final) for p, (_, c) in POLICIES.items() for e in EFFECTS for s in seeds(c)]).assign(scope=scope)


def summarize(runs):
    rows = []
    for (scope, effect), part in runs.groupby(["scope", "effect"], sort=False):
        mean = part.assign(error_um=part.error_um.abs()).groupby(["policy", "day", "wafer"], as_index=False).error_um.mean().rename(columns={"policy": "model"})
        for policy, g in part.groupby("policy", sort=False):
            change = b06.compare(mean, policy, "none")
            rows.append({"scope": scope, "effect_um_per_s": effect, "policy": policy, "rmse_um": rmse(g), "mae_um": g.error_um.abs().mean(), "bias_um": g.error_um.mean(),
                         "within_tolerance": (g.error_um.abs() <= TOLERANCE_UM).mean(), "mean_abs_change_s": g.change_s.abs().mean(), "max_abs_change_s": g.change_s.abs().max(),
                         "outside_observed_time": g.outside.mean(), "delta_mae_um": change["delta_mae_um"], "ci95_low": change["ci95_low"], "ci95_high": change["ci95_high"],
                         "lots_improved": change["lots_improved"], "lots": change["lots"]})
    return pd.DataFrame(rows)


def ignition(raw):
    """웨이퍼마다 SF6 가스를 흘린 시간과, 그중 플라스마가 켜져 실제로 깎은 시간을 나눈다."""
    import h5py

    rows = []
    with h5py.File(raw / "Dictionary_process.nc", "r") as h:
        dictionary = h["data"][:]
    with h5py.File(raw / "Process_data.nc", "r") as h:
        for name in sorted(h.keys()):
            g = h[name]
            columns = [(n.decode() if isinstance(n, bytes) else str(n)).removeprefix(r3.PREFIX) for n in g["feature"][:]]
            df = pd.DataFrame(r3.decode(g["data"][:], dictionary), columns=columns)
            gas, etch = (df.Gas5Flow > .5 * df.Gas5Flow.max()).to_numpy(), r3.phase_masks(df)["sf6"]
            starts = lambda mask: int((np.diff(np.r_[0, mask.astype(int)]) == 1).sum())
            rows.append({"day": name[4:14].replace("_", "-"), "wafer": int(name[-2:]), "gas_s": gas.sum() / 5, "etch_s": etch.sum() / 5,
                         "lost_s": (gas & ~etch).sum() / 5, "gas_pulses": starts(gas), "etch_cycles": starts(etch)})
    return pd.DataFrame(rows)


def figure(runs, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": ["Malgun Gothic", "NanumGothic", "DejaVu Sans"], "axes.unicode_minus": False, "axes.spines.top": False, "axes.spines.right": False})
    part = runs[(runs.scope == "leave_lot") & (runs.effect == MAIN)]
    fig, axes = plt.subplots(1, 4, figsize=(13, 3.9), sharey=True, constrained_layout=True)
    for ax, (policy, title) in zip(axes, NAMES.items()):
        g = part[part.policy == policy]
        ax.axhspan(GOAL_UM - TOLERANCE_UM, GOAL_UM + TOLERANCE_UM, color="#f0efec", lw=0)
        ax.axhline(GOAL_UM, color="#898781", lw=1)
        for _, lot in g.groupby("lot"):
            ax.plot(lot.wafer, lot.depth_um, "-o", ms=4, lw=1.5, color="#b5b4ae" if policy == "none" else "#2a78d6", alpha=.8)
        ax.set_title(title, loc="left", fontsize=11)
        ax.set_xlabel(f"로트 안 순번\n목표와의 오차(RMSE) {rmse(g):.2f} µm")
        ax.set_xticks(range(1, 11))
    axes[0].set_ylabel("웨이퍼 평균 깊이 (µm)")
    axes[0].annotate("회색 띠: 목표 ±0.2 µm", (.03, .04), xycoords="axes fraction", fontsize=9, color="#52514e")
    fig.suptitle("모의실험: 선 하나가 로트 하나 (첫 칸만 실제 측정값)", x=.01, ha="left", fontsize=12)
    fig.savefig(path, dpi=130)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--raw", type=Path, help="원본 폴더. 주면 ignition.csv도 다시 만든다")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    save = lambda frame, name: frame.to_csv(args.out / name, index=False, float_format="%.6g")
    if args.raw:
        save(ignition(args.raw), "ignition.csv")
    data = load()
    jobs = [(data[data.lot <= TRAIN_LOTS], data[data.lot > TRAIN_LOTS], "chronological")]
    jobs += [(data[data.lot != lot], data[data.lot == lot], "leave_lot") for lot in sorted(data.lot.unique())]
    with ProcessPoolExecutor(args.workers) as pool:
        runs = pd.concat(pool.map(run, jobs), ignore_index=True)
    table = summarize(runs)
    save(table, "summary.csv"), save(runs[runs.effect == MAIN], "runs.csv")
    figure(runs, args.out / "control.png")
    lots = [data[data.lot == lot] for lot in sorted(data.lot.unique())]
    rng = np.random.default_rng(0)
    boot = [slope(pd.concat([lots[i].assign(lot=k) for k, i in enumerate(rng.integers(0, len(lots), len(lots)))])) for _ in range(1000)]
    facts = {"slope_um_per_s": slope(data), "slope_ci95": np.percentile(boot, [2.5, 97.5]).tolist(), "gain_used": sorted(runs.gain.round(4).unique().tolist()),
             "observed_time_s": [float(data[TIME].min()), float(data[TIME].max())]}
    (args.out / "facts.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    print(table.drop(columns=["lots"]).round(3).to_string(index=False), json.dumps(facts), sep="\n\n")


if __name__ == "__main__":
    main()
