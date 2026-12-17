"""B06: 리드미 기준으로 정답(깊이)과 입력을 다시 정리하고 예측을 개선해 본다.

결과를 보기 전에 정한 것
- 정답: 89점 깊이 = 단차 - 남은 산화막. 산화막 쪽에 로트별 측정 치우침이 있어, 배울 때는 단차에서 학습 로트의 평균 산화막만 뺀 값을 쓴다.
- 채점: 주 채점은 원래 정답(89점 깊이)이다. 정리한 정답 채점은 참고다.
- 입력: 청소 뒤 몇 번째인지(매끄러운 곡선), 실제로 깎은 SF6 시간, 로트 이름표 노릇을 하는 4개를 뺀 센서.
- 채택: 로트 빼기 88장에서 채택 모델보다 MAE가 줄고, 로트 재표집 95% 구간이 0보다 작고, 10개 로트 중 7개 이상이 좋아질 때만.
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
from experiments.b06_improve import TRAIN_LOTS, load  # noqa: E402
from experiments.b06_structure import INPUTS, SENSORS, TARGET, TIME, Depth  # noqa: E402

LOT_LABELS = ["Heater2Temp", "Heater4Temp", "HeliumBPFlow", "ForeLinePressure"]   # 1~7번 로트에서 변동의 80% 이상이 로트 사이 차이
INPUTS["time+kept"] = [[TIME], [c for c in SENSORS if c not in LOT_LABELS]]
CLEAN = "clean_um"
# 이름: (입력, 순번 곡선, 배우는 정답). ridge는 지금 채택한 모델
MODELS = {"adopted": ("ridge", None, TARGET), "adopted_clean": ("ridge", None, CLEAN), "time_curve": ("sf6", "smooth", CLEAN), "standard": ("time+kept", "smooth", CLEAN)}
MAIN = "standard"
MEASURE = {"none": (), **{f"wafer{k}": (k,) for k in range(1, 6)}, "all": tuple(range(1, 11))}
COMMON = 6     # 1~5번을 잰 효과는 모두 같은 6번 이후 웨이퍼로 비교한다


def metrology(raw):
    """웨이퍼 평균: 89점 단차와 산화막, 같은 아홉 자리에서 당일(9점)과 2025년(89점) 측정의 차이."""
    full = r3._wafer_key(pd.read_csv(raw / "Si_Oxide_etch_89_points.csv"))
    nine = r3._wafer_key(pd.read_csv(raw / "Si_Oxide_etch_9_points.csv").dropna(subset=["experiment_key"]))
    key = ["day", "wafer"]
    out = full.groupby(key).agg(step_um=("stepheight", "mean"), oxide_left_um=("postox_thickness", "mean"), oxide_filled_points=("postox_thickness_nan", lambda s: s.isna().sum()))
    same = full.merge(nine, on=[*key, "X", "Y"], suffixes=("", "_day"))
    same["step_shift_um"] = same.stepheight - same.stepheight_day
    same["oxide_shift_um"] = same.postox_thickness - same.postox_thickness_day
    same["oxide_left_day_um"] = same.postox_thickness_day
    return out.join(same.groupby(key)[["step_shift_um", "oxide_shift_um", "oxide_left_day_um"]].mean()).reset_index()


def forecast(model, train, test, measured):
    """measured 순번을 재면 같은 로트의 뒤쪽 웨이퍼 예측에만 쓴다."""
    test = test.sort_values("wafer")
    out = np.empty(len(test))
    for i, w in enumerate(test.wafer):
        seen = test[(test.wafer < w) & test.wafer.isin(measured)]
        out[i] = model.predict(pd.concat([train, seen]), test.iloc[[i]])[0][0]
    return out


def run(job):
    train, test, scope = job
    test = pd.concat([g.sort_values("wafer") for _, g in test.groupby("lot")])
    oxide = train.oxide_left_um.mean()       # 정리한 정답과 원래 정답 사이의 상수. 시험 로트는 쓰지 않는다
    train, test = (d.assign(**{CLEAN: d.step_um - oxide}) for d in (train, test))
    parts = []
    for name, (inputs, curve, target) in MODELS.items():
        a, b = train.assign(**{TARGET: train[target]}), test.assign(**{TARGET: test[target]})
        if inputs == "ridge":
            _, alpha = b06.select(a, ["sensors"])
            predictions = {"none": b06.fit_predict(a, b, b06.MODELS["sensors"], alpha)}
        else:
            model = Depth(a, inputs, curve)
            predictions = {m: np.concatenate([forecast(model, a, g, w) for _, g in b.groupby("lot")]) for m, w in MEASURE.items()}
        for m, p in predictions.items():
            parts.append(test[["day", "lot", "wafer"]].assign(scope=scope, model=name, measure=m, actual_um=test[TARGET], clean_um=test[CLEAN], predicted_um=p,
                                                              error_um=p - test[TARGET], clean_error_um=p - test[CLEAN], is_measured=test.wafer.isin(MEASURE[m]) & (m != "all")))
    return pd.concat(parts)


def score(runs):
    rms, rows = lambda e: float(np.sqrt((e ** 2).mean())), []
    for (scope, model, measure), g in runs.groupby(["scope", "model", "measure"], sort=False):
        left, late = g[~g.is_measured], g[g.wafer >= COMMON]
        rows.append({"scope": scope, "model": model, "measure": measure, "wafers": len(left), "rmse_um": rms(left.error_um), "mae_um": left.error_um.abs().mean(),
                     "rmse_clean_um": rms(left.clean_error_um), "mae_clean_um": left.clean_error_um.abs().mean(),
                     "rmse_from_6th_um": rms(late.error_um), "rmse_clean_from_6th_um": rms(late.clean_error_um)})
    return pd.DataFrame(rows)


def compare(runs):
    """채택 모델과의 비교(재지 않음), 그리고 한 장을 쟀을 때와 재지 않았을 때의 비교(6번 이후)."""
    lots, rows = runs[runs.scope == "leave_lot"], []
    for column in ("error_um", "clean_error_um"):
        table = lots.assign(error_um=lots[column])
        none = table[table.measure == "none"]
        for name in list(MODELS)[1:]:
            rows.append({"question": "모델", "score": column, **b06.compare(none, name, "adopted")})
        late = table[(table.model == MAIN) & (table.wafer >= COMMON)].assign(model=lambda d: d.measure)
        for m in list(MEASURE)[1:]:
            rows.append({"question": "실측", "score": column, **b06.compare(late, m, "none")})
    return pd.DataFrame(rows)


def one_measurement(runs):
    """k번까지는 채택 모델, k번을 잰 뒤에는 standard로 예측하는 운영 방식을 채택 모델만 쓸 때와 비교한다. 첫 결과를 본 뒤 추가했다."""
    rms, rows = lambda e: float(np.sqrt((e ** 2).mean())), []
    for scope, part in runs.groupby("scope", sort=False):
        base = part[(part.model == "adopted") & (part.measure == "none")]
        for k in range(1, COMMON):
            new = part[(part.model == MAIN) & (part.measure == f"wafer{k}") & (part.wafer > k)]
            old, early = base[base.wafer > k], base[base.wafer < k]
            for column in ("error_um", "clean_error_um"):
                both = pd.concat([new.assign(model="new"), old.assign(model="old")])
                change = b06.compare(both.assign(error_um=both[column]), "new", "old")
                rows.append({"scope": scope, "score": column, "measured_wafer": k, "later_wafers": len(new), "adopted_rmse_um": rms(old[column]), "new_rmse_um": rms(new[column]),
                             **{c: change[c] for c in ("delta_mae_um", "ci95_low", "ci95_high", "lots_improved", "lots")},
                             "all_unmeasured_wafers": len(early) + len(new), "adopted_all_rmse_um": rms(pd.concat([early, old])[column]), "mixed_all_rmse_um": rms(pd.concat([early, new])[column])})
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--raw", type=Path, help="원본 폴더. 주면 metrology.csv를 다시 만든다")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    save = lambda frame, name: frame.to_csv(args.out / name, index=False, float_format="%.6g")
    if args.raw:
        save(metrology(args.raw), "metrology.csv")
    data = load().merge(pd.read_csv(args.out / "metrology.csv"), on=["day", "wafer"], validate="one_to_one")
    jobs = [(data[data.lot != lot], data[data.lot == lot], "leave_lot") for lot in sorted(data.lot.unique())]
    jobs.append((data[data.lot <= TRAIN_LOTS], data[data.lot > TRAIN_LOTS], "chronological"))
    with ProcessPoolExecutor(args.workers) as pool:
        runs = pd.concat(pool.map(run, jobs), ignore_index=True)
    table, pairs = score(runs), compare(runs)
    main_row = pairs[(pairs.question == "모델") & (pairs.score == "error_um") & (pairs.model == MAIN)].iloc[0]
    adopt = bool(main_row.delta_mae_um < 0 and main_row.ci95_high < 0 and main_row.lots_improved >= 7)
    by_lot = data.groupby("lot")[["step_shift_um", "oxide_shift_um", "oxide_left_um", "oxide_left_day_um"]].mean().reset_index()
    save(table, "summary.csv"), save(pairs, "comparison.csv"), save(runs, "predictions.csv"), save(by_lot, "metrology_by_lot.csv")
    one = one_measurement(runs)
    save(one, "one_measurement.csv")
    (args.out / "decision.json").write_text(json.dumps({"main_model": MAIN, "adopt": adopt}, indent=2) + "\n", encoding="utf-8")
    print(by_lot.round(3).to_string(index=False), table.round(3).to_string(index=False), pairs.round(3).to_string(index=False), one.round(3).to_string(index=False), f"채택: {adopt}", sep="\n\n")


if __name__ == "__main__":
    main()
