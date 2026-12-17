"""전처리와 모델을 한 번에 하나씩 바꿔 식각 깊이(웨이퍼 평균, µm) 예측 오차를 비교한다.

예측 시점은 식각 종료 후, 계측 전이다. 설정은 학습 로트 안에서만 고르고 시험 로트는 원본으로 한 번 채점한다.
지시문: docs/prompts/bosch-oes-preprocessing-analysis.md 4장
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b02_oes_alignment as align  # noqa: E402
from experiments import b06_depth_model as b06  # noqa: E402
from experiments.b02_research_preprocessing import in_gap, load_cache, lot_splits, transplant, wafer_key  # noqa: E402
from experiments.r3_fdc_bosch import FEATURES, ridge_fit  # noqa: E402

TARGET, RATIO, BASE, QUALITY = b06.TARGET, b06.RATIO, b06.BASE, b06.QUALITY
OUTPUT = b06.OUTPUT


def pls_fit(X, y, components):
    """PLS1 (NIPALS). 열마다 표준화한다."""
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    E, f, ym = (X - mu) / sd, y - y.mean(), y.mean()
    W, P, q = [], [], []
    for _ in range(int(components)):
        w = E.T @ f
        w /= np.linalg.norm(w)
        score = E @ w
        p = E.T @ score / (score @ score)
        b = f @ score / (score @ score)
        E, f = E - np.outer(score, p), f - b * score
        W.append(w), P.append(p), q.append(b)
    W, P = np.array(W).T, np.array(P).T
    beta = W @ np.linalg.solve(P.T @ W, np.array(q))
    return lambda Xn: ym + ((Xn - mu) / sd) @ beta


def ridge(train, test, columns, alpha):
    return ridge_fit(train[columns].to_numpy(float), train[TARGET].to_numpy(float), alpha)(test[columns].to_numpy(float))


def pls(train, test, columns, components):
    return pls_fit(train[columns].to_numpy(float), train[TARGET].to_numpy(float), components)(test[columns].to_numpy(float))


def per_cycle(train, test, columns, alpha):
    """깊이 = 장비 로그의 SF6 주기 수 x 주기당 식각량. 주기당 식각량만 회귀한다."""
    rate = ridge_fit(train[columns].to_numpy(float), (train[TARGET] / train["cycles"]).to_numpy(float), alpha)
    return rate(test[columns].to_numpy(float)) * test["cycles"].to_numpy(float)


# 2026-12-16 기준 모델의 입력 그대로: 전체 일련번호 + 커패시터 위치 2개를 뺀 센서 + 공정 시간
LEGACY = ["seq", *(c for c in FEATURES if not c.endswith("Capacitor")), *b06.TIMES]
R, K = b06.ALPHAS, (1, 2, 3, 4)
suffixed = lambda suffix: [c + suffix for c in RATIO]
# 이름: (예측 함수, 입력, 후보 설정, 증강 사본을 학습에 더하는가)
MODELS = {
    "legacy_seq_sensors": (ridge, LEGACY, R, False),
    "legacy_seq_sensors_oes": (ridge, [*LEGACY, *RATIO], R, False),
    "no_order_sensors": (ridge, FEATURES, R, False),
    "position_sensors": (ridge, ["wafer", *FEATURES], R, False),
    "base": (ridge, BASE, R, False),
    "base_oes": (ridge, [*BASE, *RATIO], R, False),
    "base_oes_interpolated": (ridge, [*BASE, *suffixed("_interpolated")], R, False),
    "base_oes_limited": (ridge, [*BASE, *suffixed("_limited")], R, False),
    "base_oes_quality": (ridge, [*BASE, *RATIO, *QUALITY], R, False),
    "base_oes_augmented": (ridge, [*BASE, *RATIO], R, True),
    "base_pls": (pls, BASE, K, False),
    "cycles_x_rate": (per_cycle, ["wafer", *FEATURES], R, False),
}
PAIRS = (("legacy_seq_sensors_oes", "legacy_seq_sensors"), ("position_sensors", "no_order_sensors"),
         ("base", "position_sensors"), ("base_oes", "base"), ("base_oes_interpolated", "base_oes"),
         ("base_oes_limited", "base_oes"), ("base_oes_quality", "base_oes"), ("base_oes_augmented", "base_oes"),
         ("base_pls", "base"), ("cycles_x_rate", "base"))


def fit_predict(train, test, copies, name, setting):
    predict, columns, _, augmented = MODELS[name]
    if augmented:
        train = pd.concat([train, copies[copies.day.isin(train.day)]])
    return predict(train, test, columns, setting)


def choose(train, copies, name):
    """학습 로트만 받아 설정을 고른다."""
    def cost(setting):
        return np.concatenate([np.abs(fit_predict(train[train.day != d], train[train.day == d], copies, name, setting)
                                      - train.loc[train.day == d, TARGET]) for d in train.day.unique()]).mean()
    return min(MODELS[name][2], key=cost)


def evaluate(data, copies, name, mode):
    rows = []
    for day in sorted(data.day.unique()):
        train, test = data[data.day != day if mode == "lot_holdout" else data.day < day], data[data.day == day]
        if train.day.nunique() < b06.MIN_TRAIN_LOTS:
            continue
        setting = choose(train, copies, name)
        fitted = np.abs(fit_predict(train, train, copies, name, setting) - train[TARGET]).mean()
        rows.append(pd.DataFrame({"validation": mode, "model": name, "day": day, "wafer": test.wafer, "setting": setting,
                                  "actual_um": test[TARGET], "predicted_um": fit_predict(train, test, copies, name, setting),
                                  "train_mae_um": fitted}))
    out = pd.concat(rows, ignore_index=True)
    return out.assign(error_um=out.predicted_um - out.actual_um)


def oes_table(cache, shifts, seed):
    """웨이퍼별 로그비 특징(관측만·전부 보간·0.2초까지 보간)과 증강 사본의 특징."""
    rows, copies = [], []
    splits = lot_splits(cache)
    for (day, wafer), w in cache.items():
        shift, s, line = shifts[day, wafer], w["s"], w["traces"]
        features = lambda s, line, shift: align.optical_features(w["t"], w["rf"], w["gas5"], s, line, shift)
        x = np.arange(0, s[-1], np.median(np.diff(s)))
        full = np.array([np.interp(x, s, v) for v in line])
        keep = ~in_gap(x, s, 0.2)
        active = w["rf"] > w["rf"].max() / 2
        sf6 = (w["gas5"] > w["gas5"].max() / 2) & active
        row = {"day": day, "wafer": wafer, "cycles": int((sf6[1:] & ~sf6[:-1]).sum())}
        row |= {k: v for k, v in features(s, line, shift).items() if k in RATIO}
        for suffix, values in (("_interpolated", features(x, full, shift)), ("_limited", features(x[keep], full[:, keep], shift))):
            row |= {k + suffix: v for k, v in values.items() if k in RATIO}
        rows.append(row)
        # 공백을 빌려 오는 웨이퍼도 같은 로트에서만 고른다. 그래서 이 로트가 시험이면 사본도 함께 빠진다.
        same_lot = [k for k in cache if k[0] == day and k[1] != wafer and np.diff(cache[k]["s"]).max() > .1]
        if same_lot:
            rng = np.random.default_rng([seed, int(day.replace("-", "")), wafer])
            donor = same_lot[rng.integers(len(same_lot))]
            split = next(x for x in splits if wafer_key(day, wafer) in x.train)
            s2, line2, delta = transplant(split, wafer_key(day, wafer), (s, line), {"key": wafer_key(*donor), "s": cache[donor]["s"]}, rng)
            copies.append({"day": day, "wafer": wafer, "gap_donor_wafer": donor[1], "time_shift_s": delta}
                          | {k: v for k, v in features(s2, line2, shift - delta).items() if k in RATIO})
    return pd.DataFrame(rows), pd.DataFrame(copies)


def depth_targets(raw):
    """89점 원본에서 웨이퍼 평균 깊이를 다시 계산한다. 보간된 위치는 postox_thickness_nan이 비어 있다."""
    points = pd.read_csv(raw / "Si_Oxide_etch_89_points.csv")
    if points.duplicated(["experiment_key", "X", "Y"]).any():
        raise ValueError("같은 위치가 두 번 이상 있다")
    measured = points[points.postox_thickness_nan.notna()].groupby("experiment_key").si_etch.agg(["mean", "size"])
    out = points.groupby("experiment_key").si_etch.agg(["mean", "size"]).join(measured.add_suffix("_measured")).reset_index()
    out["day"], out["wafer"] = out.experiment_key.str[:10], out.experiment_key.str[11:].astype(int)
    return out.rename(columns={"mean": "raw_um", "size": "sites", "mean_measured": "measured_only_um", "size_measured": "measured_sites"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261217)
    args = parser.parse_args()
    save = lambda frame, name: frame.to_csv(args.out / name, index=False, float_format="%.6g")
    shifts = pd.read_csv(OUTPUT / "b02" / "line_alignment_96.csv").set_index(["day", "wafer"]).shift_s.to_dict()
    table, copies = oes_table(load_cache(args.cache), shifts, args.seed)
    published = pd.read_csv(OUTPUT / "b02" / "line_oes_features_96.csv")
    feature_diff = float((table.set_index(["day", "wafer"])[RATIO] - published.set_index(["day", "wafer"])[RATIO]).abs().max().max())
    data = b06.prepare(pd.read_csv(OUTPUT / "r3_fdc" / "wafer_fdc_features.csv"), published, pd.read_csv(OUTPUT / "b06" / "oes_quality.csv"))
    data = data.merge(table.drop(columns=RATIO), on=["day", "wafer"], validate="1:1")
    copies = copies.merge(data.drop(columns=RATIO), on=["day", "wafer"], validate="1:1")   # 깊이 라벨은 원래 웨이퍼 것 그대로
    targets = depth_targets(args.raw)
    data = data.merge(targets[["day", "wafer", "raw_um", "sites", "measured_only_um", "measured_sites"]], on=["day", "wafer"], validate="1:1")
    target_diff = float((data.raw_um - data[TARGET]).abs().max())
    predictions, comparisons = [], []
    for mode in ("lot_holdout", "chronological"):
        result = pd.concat([evaluate(data, copies, name, mode) for name in MODELS])
        if result.groupby("model").apply(lambda g: tuple(sorted(zip(g.day, g.wafer)))).nunique() != 1:
            raise AssertionError("모델마다 평가 웨이퍼가 다르다")
        predictions.append(result)
        comparisons += [{"validation": mode, **b06.compare(result, a, b)} for a, b in PAIRS]
    predictions = pd.concat(predictions, ignore_index=True)
    summary = b06.summarize(predictions).merge(predictions.groupby(["validation", "model"]).error_um.mean().rename("bias_um").reset_index())
    lots = predictions.assign(abs_um=predictions.error_um.abs()).groupby(["validation", "model", "day"]).agg(
        wafers=("abs_um", "size"), mae_um=("abs_um", "mean"), bias_um=("error_um", "mean")).reset_index()
    pivot = lots.pivot_table(index=["validation", "day"], columns="model", values="mae_um")
    for row in comparisons:
        change = (pivot[row["model"]] - pivot[row["reference"]]).loc[row["validation"]].dropna()
        row["worst_lot"], row["worst_lot_change_um"] = change.idxmax(), change.max()
    sensitivity = []
    for label, frame in (("89점 전체", data), ("보간 위치 제외", data.assign(**{TARGET: data.measured_only_um})),
                         ("보간 위치가 있는 웨이퍼 제외", data[data.measured_sites == data.sites])):
        for name in ("base", "base_oes"):
            out = evaluate(frame, copies, name, "lot_holdout")
            sensitivity.append({"target": label, "model": name, "wafers": len(out), "mae_um": out.error_um.abs().mean()})
    save(predictions, "depth_predictions.csv"), save(summary, "depth_summary.csv"), save(lots, "depth_by_lot.csv")
    save(pd.DataFrame(comparisons), "depth_comparisons.csv"), save(pd.DataFrame(sensitivity), "depth_target_sensitivity.csv")
    save(copies[["day", "wafer", "gap_donor_wafer", "time_shift_s"]], "depth_augmented_sources.csv")
    checks = {"oes_feature_max_diff_vs_b02": feature_diff, "target_max_diff_um_vs_raw": target_diff, "wafers": len(data),
              "wafers_with_interpolated_sites": int((data.measured_sites != data.sites).sum()),
              "sites_per_wafer": sorted(map(int, data.sites.unique())), "augmented_copies": len(copies),
              "cycles_range": [int(data.cycles.min()), int(data.cycles.max())]}
    (args.out / "depth_checks.json").write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
    print(summary.round(3).to_string(index=False), pd.DataFrame(comparisons).round(3).to_string(index=False),
          pd.DataFrame(sensitivity).round(3).to_string(index=False), checks, sep="\n\n")


if __name__ == "__main__":
    main()
