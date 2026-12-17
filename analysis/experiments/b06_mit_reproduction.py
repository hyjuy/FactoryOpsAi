"""Li 등, "Learning to Measure" (arXiv 2612.06659v1)의 예측·오차 범위·측정 선택을 논문 설명만 보고 다시 만든 것.

논문과 같은 점: 88장을 시간순으로 한 장씩, 1~7번 로트로 준비하고 8~10번 로트(23장)로 채점, 평균 깊이→89지점 2단계 베이지안 선형 회귀,
지연 0~3장, 역확률 가중 적응형 오차 범위(식 9), 측정 확률 하한 0.1.
논문에 없어 정한 것: 사전 분산과 잡음은 1~7번 로트의 주변우도 최대화, κ 5개는 같은 가중치, 입력은 1~7번 로트 범위로 제한, 대기시간은 5분 초과 여부.
만들지 않은 것: 특징 177개·fPCA 입력, 가우시안 과정 비교, myopic·DP·강화학습 정책.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b06_depth_model as b06  # noqa: E402
from experiments.r3_fdc_bosch import LOT_CONDITIONING  # noqa: E402

TRAIN_LOTS, ALPHA, Z90, TOLERANCE, PI_MIN = 7, 0.1, 1.645, 0.15, 0.1
KAPPAS = np.array([0.01, 0.02, 0.05, 0.1, 0.2])
HISTORY = ["condition_cycles", "on_si", "on_sio2", "lead_in_s", "rf_starts", "long_idle"]
PHYSICS = ["f_main", "c2_f_deposition", "c2_share_deposition", "f703_f685_main", "vpp_breakthrough", "vpp_main", "load_cap_main",
           "reflected_deposition", "helium_main", "heater2_main", "heater4_main", "foreline_main"]
# 이름: (로트·순번 표시를 쓰는가, 장비 이력, 센서 특징)
INPUTS = {"past_only": (False, [], []), "history_no_ids_physics": (False, HISTORY, PHYSICS), "history": (True, HISTORY, []),
          "history_physics": (True, HISTORY, PHYSICS), "ours_online": (True, HISTORY, [c for c in b06.BASE if c != "wafer"])}
PAPER = {  # 표 1: 지연 없음 (지점, 평균), 지연 0~3장 (지점, 평균)
    "past_only": (.383, .357, .386, .360), "history_no_ids_physics": (.332, .315, .327, .314),
    "history": (.125, .077, .147, .098), "history_physics": (.124, .077, .137, .087)}


def design(data, name):
    """절편과 표준화한 입력. 평균·표준편차·허용 범위는 1~7번 로트만으로 정한다. 두 번째 값은 사전 분산을 함께 쓰는 열 묶음 번호."""
    ids, history, sensors = INPUTS[name]
    columns, groups = [np.ones(len(data))], [0]
    train = (data.lot <= TRAIN_LOTS).to_numpy()
    for group, names in ((1, history), (2, sensors)):
        for c in names:
            x = data[c].to_numpy(float)
            x = np.clip(x, x[train].min(), x[train].max())
            columns.append((x - x[train].mean()) / (x[train].std() or 1.0)), groups.append(group)
    if ids:
        for group, key, size in ((3, data.wafer, 10), (4, data.lot, 10)):
            for i in range(1, size + 1):
                columns.append((key == i).to_numpy(float)), groups.append(group)
    return np.array(columns).T, np.array(groups)


def scales(theta, groups):
    """계수 사전 분산(잡음 분산 단위). 절편은 사실상 제한하지 않는다."""
    return np.where(groups == 0, 1e6, np.exp(np.r_[0, theta])[groups])


def fit_prior(X, Y, groups):
    """주변우도를 최대로 하는 묶음별 사전 분산. Y의 열(지점)마다 잡음 분산은 따로 둔다."""
    used = sorted(set(groups) - {0})
    if not used:
        return np.zeros(groups.max(initial=0))

    def loss(part):
        theta = np.zeros(max(used))
        theta[np.array(used) - 1] = part
        C = np.eye(len(X)) + (X * scales(theta, groups)) @ X.T
        L = np.linalg.cholesky(C)
        r = np.linalg.solve(L, Y)
        return len(X) / 2 * np.log((r ** 2).mean(0)).mean() + np.log(np.diag(L)).sum()
    best = min((minimize(loss, np.full(len(used), s), method="L-BFGS-B", bounds=[(-12, 8)] * len(used)) for s in (-3.0, 1.0)), key=lambda r: r.fun)
    theta = np.zeros(max(used))
    theta[np.array(used) - 1] = best.x
    return theta


def posterior(X, Y, prior):
    """계수 평균, 계수 공분산(잡음 분산 단위), 열마다의 잡음 분산."""
    A = np.linalg.inv(X.T @ X + np.diag(1 / prior))
    coef = A @ X.T @ Y
    noise = ((Y * (Y - X @ coef)).sum(0)) / max(len(X), 1)   # 주변우도의 닫힌 해
    return coef, A, noise


class Model:
    def __init__(self, data, sites, name):
        self.X, self.groups = design(data, name)
        self.center = sites[(data.lot <= TRAIN_LOTS).to_numpy()].mean()
        self.mean, self.sites = sites.mean(1) - self.center, sites - self.center
        train = (data.lot <= TRAIN_LOTS).to_numpy()
        # 2단계: 지점 깊이 - 평균 깊이 = 지점별 (절편 + 이득·평균 깊이 + 이력). 사전에는 이득 1, 나머지 0이다.
        keep = self.groups != 2
        self.K, self.groups2 = np.column_stack([self.X[:, keep], self.mean]), np.r_[self.groups[keep], 5]
        self.prior1 = scales(fit_prior(self.X[train], self.mean[train, None], self.groups), self.groups)
        self.prior2 = scales(fit_prior(self.K[train], (self.sites - self.mean[:, None])[train], self.groups2), self.groups2)
        self.memo = {}

    def predict(self, n, seen):
        """seen에 든 웨이퍼의 실측값만으로 n번째 웨이퍼를 예측한다."""
        key = (n, tuple(seen))
        if key not in self.memo:
            x, seen = self.X[n], np.array(seen, int)
            coef, A, noise = posterior(self.X[seen], self.mean[seen, None], self.prior1)
            mean, var = float(x @ coef[:, 0]), float(noise[0] * (1 + x @ A @ x))
            coef2, A2, noise2 = posterior(self.K[seen], (self.sites - self.mean[:, None])[seen], self.prior2)
            z = np.r_[self.K[n, :-1], mean]
            gain, gain_var = 1 + coef2[-1], noise2 * A2[-1, -1]
            self.memo[key] = (mean, np.sqrt(var), mean + z @ coef2, np.sqrt(noise2 * (1 + z @ A2 @ z) + (gain ** 2 + gain_var) * var))
        return self.memo[key]


def run(model, data, policy, delayed, seed):
    """한 장씩 예측 → 측정 여부 결정 → 지연 뒤 실측값 도착. 실측값은 측정한 웨이퍼만 쓴다."""
    rng = np.random.default_rng(seed)
    q = {"mean": np.ones(len(KAPPAS)), "site": np.ones(len(KAPPAS))}
    waiting, seen, rows = [], [], []
    for n, (lot, wafer) in enumerate(zip(data.lot, data.wafer)):
        for item in [w for w in waiting if w["back"] <= n]:
            waiting.remove(item), seen.append(item["n"])
            for k in q:
                q[k] = np.clip(q[k] + KAPPAS * item[k] / item["pi"], .5, 10)
        if len(seen) < 2:   # 잡음을 추정할 자료가 없다. 측정만 한다
            pi, record = 1.0, None
        else:
            mean, sd, sites, sd_sites = model.predict(n, sorted(seen))
            width, width_sites = q["mean"].mean() * Z90 * sd, q["site"].mean() * Z90 * sd_sites
            miss = {"mean": float(abs(model.mean[n] - mean) > width), "site": float((abs(model.sites[n] - sites) > width_sites).mean())}
            risk = 2 * norm.sf(TOLERANCE / (q["mean"].mean() * sd))
            pi = max(PI_MIN, float(policy(lot=lot, wafer=wafer, n=n, risk=risk, spread=q["mean"].mean() * sd)))
            record = {"lot": lot, "wafer": wafer, "error_um": mean - model.mean[n], "site_mse": ((sites - model.sites[n]) ** 2).mean(),
                      "covered": 1 - miss["mean"], "sites_covered": 1 - miss["site"], "half_width_um": width}
            for k in q:
                q[k] = np.clip(q[k] - KAPPAS * ALPHA, .5, 10)
        measured = rng.random() < pi
        if measured:
            delay = int(rng.integers(0, 4)) if delayed else 0
            waiting.append({"n": n, "back": n + 1 + delay, "pi": pi, **(miss if record else {"mean": 0.0, "site": 0.0})})
        if record:
            rows.append(record | {"measured": measured, "n_seen": len(seen)})
    return pd.DataFrame(rows)


POLICIES = {"measure_all": lambda **k: 1, "first_of_lot": lambda **k: k["wafer"] == 1, "every_3rd": lambda **k: k["n"] % 3 == 0,
            "random_half": lambda **k: .5, "risk_0.2": lambda **k: k["risk"] > .2, "spread_0.2": lambda **k: k["spread"] > .2}


def score(runs):
    test = runs[runs.lot > TRAIN_LOTS]
    escaped = (test.error_um.abs() > TOLERANCE) & ~test.measured
    by_seed = test.groupby("seed")
    usual = test[~((test.lot == 8) & (test.wafer == 8))]   # 8월 7일 8번: 공정이 약 10분 멈춘 뒤 진행된 한 장
    return {"wafers": int(by_seed.size().iloc[0]), "mean_rmse_um": by_seed.error_um.apply(lambda e: np.sqrt((e ** 2).mean())).mean(),
            "mean_rmse_without_stop_um": usual.groupby("seed").error_um.apply(lambda e: np.sqrt((e ** 2).mean())).mean(),
            "site_rmse_um": by_seed.site_mse.apply(lambda e: np.sqrt(e.mean())).mean(), "mean_mae_um": test.error_um.abs().mean(),
            "coverage": test.covered.mean(), "site_coverage": test.sites_covered.mean(), "half_width_um": test.half_width_um.mean(),
            "measured_share": test.measured.mean(), "escape_share": escaped.mean()}


def load(raw):
    """88장의 입력표와 89지점 깊이 행렬 (시간순)."""
    out = b06.OUTPUT / "b06"
    data = pd.read_csv(b06.OUTPUT / "r3_fdc" / "wafer_fdc_features.csv").dropna(subset=[b06.TARGET])
    data = data.merge(pd.read_csv(out / "online" / "tool_history.csv"), on=["day", "wafer"], validate="1:1")
    data = data.merge(pd.read_csv(out / "mit" / "phase_features.csv"), on=["day", "wafer"], validate="1:1").sort_values(["day", "wafer"], ignore_index=True)
    kind = data.lot.map(LOT_CONDITIONING)
    data["condition_cycles"], data["on_si"], data["on_sio2"] = kind.str[0].astype(float), kind.str.endswith("-Si") * 1., kind.str.endswith("-SiO2") * 1.
    points = pd.read_csv(raw / "Si_Oxide_etch_89_points.csv")
    table = points.pivot(index="experiment_key", columns=["X", "Y"], values="si_etch")
    sites = table.loc[[f"{d}_{w:02}" for d, w in zip(data.day, data.wafer)]].to_numpy()
    if sites.shape != (88, 89) or not np.isfinite(sites).all() or np.abs(sites.mean(1) - data[b06.TARGET]).max() > 1e-3:
        raise ValueError("89지점 깊이가 웨이퍼 표와 맞지 않는다")
    return data, sites


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seeds", type=int, default=5)
    args = parser.parse_args()
    data, sites = load(args.raw)
    models = {name: Model(data, sites, name) for name in INPUTS}
    rows, wafers = [], []
    for name, model in models.items():
        for delayed in (False, True):
            runs = pd.concat([run(model, data, POLICIES["measure_all"], delayed, s).assign(seed=s) for s in (range(args.seeds) if delayed else [0])])
            paper = PAPER.get(name, (np.nan,) * 4)[2 * delayed:][:2]
            rows.append({"inputs": name, "delay": "0-3" if delayed else "0", **score(runs), "paper_site_rmse_um": paper[0], "paper_mean_rmse_um": paper[1]})
            wafers.append(runs.assign(inputs=name, delay="0-3" if delayed else "0"))
    policies = []
    for name in ("history_physics", "ours_online"):
        for policy, rule in POLICIES.items():
            runs = pd.concat([run(models[name], data, rule, True, s).assign(seed=s) for s in range(args.seeds)])
            policies.append({"inputs": name, "policy": policy, **score(runs)})
    for frame, file in ((pd.DataFrame(rows), "table1.csv"), (pd.DataFrame(policies), "policies.csv"), (pd.concat(wafers), "wafers.csv")):
        frame.to_csv(args.out / file, index=False, float_format="%.6g")
        if file != "wafers.csv":
            print(frame.round(3).to_string(index=False), "\n")
    print({n: np.round(np.unique(m.prior1), 4).tolist() for n, m in models.items()})


if __name__ == "__main__":
    main()
