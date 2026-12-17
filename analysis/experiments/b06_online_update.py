"""B06: 실측값으로 예측을 고치는 두 방식을 자료·입력·측정 장수를 똑같이 두고 비교한다.

offset  추천 1번. 다른 로트로 학습한 모델은 그대로 두고, 같은 로트에서 먼저 잰 웨이퍼의 평균 오차만큼 나머지를 옮긴다.
bayes   Li 등(arXiv 2612.06659) 방식. 실측값이 올 때마다 모든 계수와 로트 효과를 다시 계산하는 베이지안 선형 회귀.

두 방식은 같은 88장, 같은 입력, 같은 벌점 후보와 선택법, 같은 입력 범위 제한을 쓴다. 다른 것은 실측값을 반영하는 식뿐이다.
주 비교(실행 전에 정함): 로트 안 4번째 이후 웨이퍼, 로트 빼기, MAE. 어떤 방식도 예측하는 웨이퍼 자신의 실측값은 쓰지 않는다.
논문 절차 자체의 재현은 b06_mit_reproduction.py에 있다.
"""
import argparse
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_depth_model as b06  # noqa: E402
from experiments.b06_mit_reproduction import PHYSICS  # noqa: E402
from experiments.r3_fdc_bosch import LOT_CONDITIONING, ridge_fit  # noqa: E402

TARGET = b06.TARGET
HISTORY = ["position_" + str(i) for i in range(1, 11)] + ["condition_cycles", "on_si", "on_sio2", "lead_in_s", "rf_starts", "long_idle"]
INPUTS = {"ours": b06.BASE, "mit": [*HISTORY, *PHYSICS], "both": list(dict.fromkeys([*b06.BASE, *HISTORY, *PHYSICS]))}
INPUTS["ours_unlimited"] = INPUTS["ours"]   # 민감도: 입력 범위 제한 없음. 주 결과를 본 뒤 추가했다
METHODS = ("offset", "bayes")
SCHEDULES = ("none", "first1", "first2", "first3", "all", "all_delayed")
PENALTIES = (1.0, 10.0, 100.0)     # 특징 계수
LOT_PENALTIES = (0.1, 1.0, 10.0)   # 로트 효과. 작을수록 그 로트의 실측값을 더 믿는다
SEEDS = range(5)                   # all_delayed의 무작위 지연 0~3장


def tool_history(raw, cache, shifts):
    """장비 이력. 대기시간만 OES의 절대 시각을 쓴다(장비 기록 시각은 웨이퍼마다 0부터다)."""
    import h5py

    rows = []
    with h5py.File(raw / "Dictionary_process.nc", "r") as d, h5py.File(raw / "Process_data.nc", "r") as h:
        table = d["data"][:]
        for name in sorted(h):
            g, day, wafer = h[name], name[4:14].replace("_", "-"), int(name[-2:])
            columns = [n.decode().split("_")[-1] for n in g["feature"][:]]
            v, t = pd.DataFrame(table[g["data"][:]], columns=columns), g["times"][:] - g["times"][0]
            rf = v.SourceRFLoadPower.to_numpy()
            powered, start = rf > 50, int(np.flatnonzero(rf > rf.max() / 2)[0])
            with np.load(cache / f"{day}_{wafer:02}.npz") as z:
                clock = float(z["s_clock"]) - shifts[day, wafer]
            rows.append({"day": day, "wafer": wafer, "start_clock": clock, "end_clock": clock + t[-1], "lead_in_s": t[start],
                         "rf_starts": int((powered[1:start + 1] & ~powered[:start]).sum())})
    out = pd.DataFrame(rows).sort_values(["day", "wafer"])
    out["idle_s"] = out.start_clock - out.groupby("day").end_clock.shift()
    out["idle_s"] = out.idle_s.fillna(0)
    # 8일치는 웨이퍼 시각이 0초 간격으로 이어져 실제 대기시간으로 볼 수 없다. 5분 넘는 중단만 표시한다.
    out["long_idle"] = (out.idle_s > 300).astype(float)
    return out.drop(columns=["start_clock", "end_clock"])


def add_history(data, history):
    out = data.merge(history, on=["day", "wafer"], validate="1:1")
    if len(out) != len(data):
        raise ValueError("장비 이력이 없는 웨이퍼가 있다")
    for i in range(1, 11):
        out[f"position_{i}"] = (out.wafer == i).astype(float)
    kind = out.lot.map(LOT_CONDITIONING)
    out["condition_cycles"] = kind.str[0].astype(float)
    out["on_si"], out["on_sio2"] = (kind.str.endswith("-Si")).astype(float), (kind.str.endswith("-SiO2")).astype(float)
    return out


def measured_before(wafers, schedule, seed=0):
    """각 웨이퍼를 예측하는 순간 돌아와 있는 실측 웨이퍼 목록 (같은 로트 안)."""
    if schedule == "none":
        return {w: [] for w in wafers}
    if schedule.startswith("first"):
        return {w: [j for j in wafers if j < w and j <= int(schedule[5:])] for w in wafers}
    delay = np.random.default_rng([seed, len(wafers)]).integers(0, 4, 11) if schedule == "all_delayed" else np.zeros(11, int)
    return {w: [j for j in wafers if j + 1 + delay[j] <= w] for w in wafers}


def bayes(X, y, lots, x, lot, penalty, lot_penalty):
    """계수 ~ N(0, 1/penalty), 로트 효과 ~ N(0, 1/lot_penalty) (잡음 분산 단위)인 선형 회귀의 사후 평균 예측."""
    mu, sd = X.mean(0), X.std(0)
    sd[sd < 1e-9] = 1.0
    names = np.unique(np.append(lots, lot))
    Z = np.hstack([(X - mu) / sd, (lots[:, None] == names).astype(float)])
    z = np.hstack([(x - mu) / sd, np.tile(names == lot, (len(x), 1)).astype(float)])
    center = y.mean()
    prior = np.r_[np.full(X.shape[1], penalty), np.full(len(names), lot_penalty)]
    return center + z @ np.linalg.solve(Z.T @ Z + np.diag(prior), Z.T @ (y - center))


def predict_lot(train, test, inputs, method, schedule, setting, seed=0):
    """train: 다른 로트(모두 실측). test: 로트 하나. 웨이퍼마다 그 시점까지 돌아온 실측값만 쓴다."""
    columns, (penalty, lot_penalty) = INPUTS[inputs], setting
    known = measured_before(list(test.wafer), schedule, seed)
    X, y = train[columns].to_numpy(float), train[TARGET].to_numpy(float)
    Xt, yt, wafers = test[columns].to_numpy(float), test[TARGET].to_numpy(float), test.wafer.to_numpy()
    if inputs != "ours_unlimited":
        Xt = np.clip(Xt, X.min(0), X.max(0))   # 학습 로트에서 본 범위 밖으로 선형 외삽하지 않는다 (두 방식 모두)
    base = ridge_fit(X, y, penalty)(Xt) if method == "offset" else None
    lots, day, out = train.day.to_numpy(), test.day.iloc[0], np.empty(len(test))
    for used in {tuple(v) for v in known.values()}:
        rows, query = np.isin(wafers, used), np.array([tuple(known[w]) == used for w in wafers])
        if method == "offset":
            out[query] = base[query] + (yt[rows] - base[rows]).sum() / (rows.sum() + lot_penalty)
        else:
            out[query] = bayes(np.vstack([X, Xt[rows]]), np.r_[y, yt[rows]], np.r_[lots, np.full(rows.sum(), day)],
                               Xt[query], day, penalty, lot_penalty)
    return out


def choose(train, inputs, method, schedule):
    """학습 로트만 받아 로트 빼기로 벌점을 고른다."""
    def cost(setting):
        return np.concatenate([np.abs(predict_lot(train[train.day != d], train[train.day == d], inputs, method, schedule, setting)
                                      - train.loc[train.day == d, TARGET]) for d in train.day.unique()]).mean()
    grid = [(p, 1.0) for p in PENALTIES] if method == "offset" and schedule == "none" else itertools.product(PENALTIES, LOT_PENALTIES)
    return min(grid, key=cost)


def evaluate(job):
    data, inputs, method, schedule, mode = job
    rows = []
    for day in sorted(data.day.unique()):
        train, test = data[data.day != day if mode == "lot_holdout" else data.day < day], data[data.day == day]
        if train.day.nunique() < b06.MIN_TRAIN_LOTS:
            continue
        setting = choose(train, inputs, method, schedule)
        for seed in SEEDS if schedule == "all_delayed" else (0,):
            known = measured_before(list(test.wafer), schedule, seed)
            rows.append(pd.DataFrame({"validation": mode, "inputs": inputs, "method": method, "schedule": schedule, "seed": seed, "day": day, "wafer": test.wafer,
                                      "penalty": setting[0], "lot_penalty": setting[1], "actual_um": test[TARGET],
                                      "predicted_um": predict_lot(train, test, inputs, method, schedule, setting, seed),
                                      "measured_used": [len(known[w]) for w in test.wafer]}))
    out = pd.concat(rows, ignore_index=True)
    return out.assign(error_um=out.predicted_um - out.actual_um)


def scopes(p):
    last3 = sorted(p.day.unique())[-3:]
    yield "로트 빼기, 4번째 이후 (주 비교)", p[(p.validation == "lot_holdout") & (p.wafer >= 4)]
    yield "시간순, 4번째 이후", p[(p.validation == "chronological") & (p.wafer >= 4)]
    stop = (p.day == "2024-08-07") & (p.wafer == 8)   # 공정이 약 10분 멈춘 뒤 진행된 한 장
    yield "로트 빼기, 4번째 이후, 중단 웨이퍼 제외", p[(p.validation == "lot_holdout") & (p.wafer >= 4) & ~stop]
    yield "로트 빼기, 전체", p[p.validation == "lot_holdout"]
    yield "시간순, 마지막 3개 로트 전체 (논문과 같은 23장)", p[(p.validation == "chronological") & p.day.isin(last3)]


def main():
    from concurrent.futures import ProcessPoolExecutor

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--raw", type=Path, help="주면 장비 이력을 원본에서 다시 만든다")
    parser.add_argument("--cache", type=Path, help="b02_research_signals.py의 출력 (--raw와 함께)")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    oes = pd.read_csv(b06.OUTPUT / "b02" / "line_oes_features_96.csv")
    path = b06.OUTPUT / "b06" / "online" / "tool_history.csv"
    if args.raw:
        shifts = pd.read_csv(b06.OUTPUT / "b02" / "line_alignment_96.csv").set_index(["day", "wafer"]).shift_s.to_dict()
        path = args.out / "tool_history.csv"
        tool_history(args.raw, args.cache, shifts).to_csv(path, index=False, float_format="%.8g")
    data = add_history(b06.prepare(pd.read_csv(b06.OUTPUT / "r3_fdc" / "wafer_fdc_features.csv"), oes,
                                   pd.read_csv(b06.OUTPUT / "b06" / "oes_quality.csv")), pd.read_csv(path))
    data = data.merge(pd.read_csv(b06.OUTPUT / "b06" / "mit" / "phase_features.csv"), on=["day", "wafer"], validate="1:1")
    jobs = [(data, i, m, s, v) for v in ("lot_holdout", "chronological") for m in ("bayes", "offset") for i in INPUTS for s in SCHEDULES]
    with ProcessPoolExecutor(args.workers) as pool:
        predictions = pd.concat(pool.map(evaluate, jobs), ignore_index=True)
    rows, pairs = [], []
    for scope, part in scopes(predictions):
        for (inputs, schedule, method), g in part.groupby(["inputs", "schedule", "method"], sort=False):
            rows.append({"scope": scope, "inputs": inputs, "schedule": schedule, "method": method,
                         "wafers": g.drop_duplicates(["day", "wafer"]).shape[0], "mae_um": g.error_um.abs().mean(),
                         "rmse_um": np.sqrt((g.error_um ** 2).mean()), "bias_um": g.error_um.mean(), "measured_used_mean": g.measured_used.mean()})
        mean = part.assign(error_um=part.error_um.abs(), model=part.inputs + "|" + part.method + "|" + part.schedule).groupby(
            ["model", "day", "wafer"], as_index=False).error_um.mean()
        for i, s in itertools.product(INPUTS, SCHEDULES):
            wanted = [(f"{i}|bayes|{s}", f"{i}|offset|{s}")] + [(f"{i}|{m}|{s}", f"{i}|{m}|none") for m in METHODS if s != "none"]
            if (i, s) != ("ours", "none"):
                wanted.append((f"{i}|bayes|{s}", "ours|offset|none"))
            pairs += [{"scope": scope, **b06.compare(mean, a, b)} for a, b in wanted]
    summary, pairs = pd.DataFrame(rows), pd.DataFrame(pairs)
    for frame, name in ((predictions, "predictions.csv"), (summary, "summary.csv"), (pairs, "comparisons.csv")):
        frame.to_csv(args.out / name, index=False, float_format="%.6g")
    for metric in ("mae_um", "rmse_um"):
        print(metric), print(summary.pivot_table(index=["scope", "schedule"], columns=["inputs", "method"], values=metric, sort=False).round(3).to_string())
    print(pairs[pairs.scope.str.contains("주 비교")].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
