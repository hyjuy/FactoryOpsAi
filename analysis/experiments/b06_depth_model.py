"""B06: BOSCH 식각 깊이 예측. 로트(날짜)를 통째로 빼고 평가하고, 특징과 alpha는 학습 로트 안에서만 고른다.

처리 순서는 로트 안 순번(wafer, 1~10)을 쓴다. 전체 일련번호(seq, 1~96)는 깊이와 상관이 없어
2026-12-16 분석에서 기준 모델을 불리하게 만들었다. 비교용(wrong_seq)으로만 남긴다.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.r3_fdc_bosch import FEATURES, ridge_fit  # noqa: E402

OUTPUT = Path(__file__).resolve().parents[1] / "output"
TARGET = "si_etch_um"
TIMES = ["PlasmaOnSeconds", "Sf6Seconds", "C4f8Seconds"]
RATIO = ["etch_logratio_median", "etch_logratio_iqr", "passivation_logratio_median", "passivation_logratio_iqr"]
QUALITY = ["oes_missing_frac", "oes_max_gap_s"]
ALPHAS = (1.0, 10.0, 100.0)
MIN_TRAIN_LOTS = 5
BASE = ["wafer", *FEATURES, *TIMES]
MODELS = {
    "mean": [],
    "position": ["wafer"],
    "sensors_no_time": ["wafer", *FEATURES],
    "sensors": BASE,
    "sensors_first": [*BASE, "first_wafer"],
    "sensors_oes": [*BASE, *RATIO],
    "sensors_oes_quality": [*BASE, *RATIO, *QUALITY],
    "wrong_seq": ["seq", *FEATURES, *TIMES],
    "wrong_seq_oes": ["seq", *FEATURES, *TIMES, *RATIO],
}
# auto: 학습 로트 안의 교차검증만으로 이 후보 중 하나를 고른다 (선택 편향 없는 추정)
AUTO = ("position", "sensors_no_time", "sensors", "sensors_first", "sensors_oes", "sensors_oes_quality")


def prepare(features: pd.DataFrame, oes: pd.DataFrame, quality: pd.DataFrame) -> pd.DataFrame:
    key = ["day", "wafer"]
    data = features.merge(oes, on=key, validate="1:1").merge(quality, on=key, validate="1:1")
    if not len(data) == len(features) == len(oes) == len(quality):
        raise ValueError("공정·OES·품질 표의 웨이퍼가 서로 다르다")
    for day, wafers in data.groupby("day")["wafer"]:
        if sorted(wafers) != list(range(1, len(wafers) + 1)) or len(wafers) > 10:
            raise ValueError(f"{day}: wafer가 로트 안 순번(1~10)이 아니다")
    data["first_wafer"] = (data["wafer"] == 1).astype(float)
    data = data.dropna(subset=[TARGET]).reset_index(drop=True)
    columns = sorted({c for cols in MODELS.values() for c in cols} | {TARGET})
    if not np.isfinite(data[columns].to_numpy(float)).all():
        raise ValueError("모델 입력에 빈 값이 있다")
    return data


def oes_quality(raw: Path) -> pd.DataFrame:
    """일별 OES 파일의 시각만 읽어 웨이퍼별 누락 비율과 가장 긴 공백을 센다."""
    import h5py

    rows = []
    for path in sorted(raw.glob("Day_*.nc")):
        with h5py.File(path) as h:
            for name in sorted(h):
                gaps = np.diff(h[name]["times"][:])
                rows.append({"day": path.stem[4:].replace("_", "-"), "wafer": int(name[-2:]),
                             "median_dt": np.median(gaps), "intervals": len(gaps),
                             "duration": gaps.sum(), "oes_max_gap_s": gaps.max()})
    out = pd.DataFrame(rows)
    out["oes_missing_frac"] = 1 - out["intervals"] * out["median_dt"].median() / out["duration"]
    return out[["day", "wafer", *QUALITY]]


def fit_predict(train, test, columns, alpha):
    if not columns:
        return np.full(len(test), train[TARGET].mean())
    model = ridge_fit(train[columns].to_numpy(float), train[TARGET].to_numpy(float), alpha)
    return model(test[columns].to_numpy(float))


def select(train, names):
    """학습 로트만 받아 (모델, alpha)를 고른다. 시험 로트는 인자로 들어오지 않는다."""
    best = None
    for name in names:
        for alpha in ALPHAS if MODELS[name] else (1.0,):
            errors = [np.abs(fit_predict(train[train.day != d], train[train.day == d], MODELS[name], alpha)
                             - train.loc[train.day == d, TARGET]) for d in train.day.unique()]
            score = np.concatenate(errors).mean()
            if best is None or score < best[0]:
                best = (score, name, alpha)
    return best[1], best[2]


def evaluate(data, names, mode, label=None):
    rows = []
    for day in sorted(data.day.unique()):
        train = data[data.day != day if mode == "lot_holdout" else data.day < day]
        test = data[data.day == day]
        if train.day.nunique() < MIN_TRAIN_LOTS:
            continue
        name, alpha = select(train, names)
        train_mae = np.abs(fit_predict(train, train, MODELS[name], alpha) - train[TARGET]).mean()
        rows.append(pd.DataFrame({"validation": mode, "model": label or names[0], "day": day, "wafer": test.wafer,
                                  "chosen": name, "alpha": alpha, "actual_um": test[TARGET],
                                  "predicted_um": fit_predict(train, test, MODELS[name], alpha),
                                  "train_mae_um": train_mae}))
    out = pd.concat(rows, ignore_index=True)
    out["error_um"] = out["predicted_um"] - out["actual_um"]
    return out


def compare(predictions, model, reference, trials=4000, seed=0):
    """같은 웨이퍼의 절대오차 차이(model - reference). 신뢰구간은 로트 단위 재표집."""
    a, b = (predictions[predictions.model == m].set_index(["day", "wafer"])["error_um"].abs() for m in (model, reference))
    lots = [g.to_numpy() for _, g in (a - b.loc[a.index]).groupby(level="day")]
    rng = np.random.default_rng(seed)
    boot = [np.concatenate([lots[i] for i in rng.integers(0, len(lots), len(lots))]).mean() for _ in range(trials)]
    low, high = np.percentile(boot, [2.5, 97.5])
    return {"model": model, "reference": reference, "delta_mae_um": np.concatenate(lots).mean(),
            "ci95_low": low, "ci95_high": high, "lots_improved": sum(x.mean() < 0 for x in lots), "lots": len(lots)}


def summarize(predictions):
    rows = []
    for (mode, model), g in predictions.groupby(["validation", "model"], sort=False):
        error = g["error_um"]
        rows.append({"validation": mode, "model": model, "wafers": len(g), "test_lots": g.day.nunique(),
                     "train_mae_um": g.groupby("day").train_mae_um.first().mean(), "mae_um": error.abs().mean(),
                     "rmse_um": np.sqrt((error ** 2).mean()), "max_um": error.abs().max(),
                     "r2": 1 - (error ** 2).sum() / ((g.actual_um - g.actual_um.mean()) ** 2).sum()})
    return pd.DataFrame(rows)


def shuffled_r2(data, name, repeats, seed=0):
    """정답을 섞은 자료의 R2. 정보가 새지 않으면 0 근처나 음수여야 한다."""
    rng = np.random.default_rng(seed)
    return [float(summarize(evaluate(data.assign(**{TARGET: rng.permutation(data[TARGET])}), [name], "lot_holdout")).r2[0])
            for _ in range(repeats)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--raw", type=Path, help="원본 폴더. 주면 OES 품질표를 다시 만든다")
    parser.add_argument("--shuffles", type=int, default=20)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    quality_path = OUTPUT / "b06" / "oes_quality.csv"
    if args.raw:
        quality_path = args.out / "oes_quality.csv"
        oes_quality(args.raw).to_csv(quality_path, index=False)
    data = prepare(pd.read_csv(OUTPUT / "r3_fdc" / "wafer_fdc_features.csv"),
                   pd.read_csv(OUTPUT / "b02" / "line_oes_features_96.csv"), pd.read_csv(quality_path))
    predictions, comparisons = [], []
    for mode in ("lot_holdout", "chronological"):
        result = pd.concat([evaluate(data, [name], mode) for name in MODELS] + [evaluate(data, AUTO, mode, "auto")])
        predictions.append(result)
        for model, reference in (("sensors", "position"), ("sensors", "sensors_no_time"), ("sensors_first", "sensors"),
                                 ("sensors_oes", "sensors"), ("sensors_oes_quality", "sensors_oes"),
                                 ("auto", "sensors"), ("wrong_seq_oes", "wrong_seq")):
            comparisons.append({"validation": mode, **compare(result, model, reference)})
    predictions = pd.concat(predictions, ignore_index=True)
    summary, comparisons = summarize(predictions), pd.DataFrame(comparisons)
    predictions.to_csv(args.out / "depth_predictions.csv", index=False)
    summary.to_csv(args.out / "depth_summary.csv", index=False)
    comparisons.to_csv(args.out / "depth_comparisons.csv", index=False)
    both = data.dropna(subset=["si_etch_9_um"])
    gauge = both[TARGET] - both["si_etch_9_um"]
    checks = {"shuffled_r2": shuffled_r2(data, "sensors_first", args.shuffles),
              "gauge_wafers": len(both), "gauge_sd_um": float(gauge.std()),
              "gauge_within_lot_sd_um": float((gauge - gauge.groupby(both.day).transform("mean")).std())}
    (args.out / "checks.json").write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
    print(summary.round(3).to_string(index=False), comparisons.round(3).to_string(index=False), sep="\n\n")
    print(predictions[predictions.model == "auto"].groupby(["validation", "chosen"]).day.nunique())
    print({k: (round(min(v), 3), round(max(v), 3)) if isinstance(v, list) else v for k, v in checks.items()})


if __name__ == "__main__":
    main()
