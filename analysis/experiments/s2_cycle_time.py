"""시나리오 2: 사이클 타임 분해 — FAB에 머무는 시간 중 가공과 대기는 각각 얼마이고, 대기는 어디에 몰리나.

입력은 시뮬레이션이 쓰는 lot_log.csv (계약: lot_id,step,layer,group,tool_id,release_time,arrive_time,start_time,
end_time,batch_id,due_time). 실제 FAB의 MES 이력과 같은 모양이라, 같은 함수를 실적 데이터에도 쓸 수 있다.

로트 한 단계의 시간을 이렇게 나눈다.
- 가공 (process): 가공 시작 → 끝 가운데 명목 처리 시간의 최대값(±변동 상한)까지
- 가공 중 고장 (in_process_down): 가공 시작 → 끝이 처리 시간 상한을 넘은 부분 (가공 중 고장 수리)
- 배치 대기 (batch_forming): 배치 설비에서 대기 로트가 최소 배치(min_lots)보다 적어 시작할 수 없던 시간
- 설비 대기 (queue): 나머지 대기 (설비가 비기를 기다린 시간)
대기 가운데 고장·PM 때문에 생긴 몫은 로그만으로는 나눌 수 없어서, 같은 시드로 고장·PM을 끈 시뮬레이션과
짝지어 비교한다 (반사실 비교, main 참고).

실행 (저장소 루트에서): python analysis/experiments/s2_cycle_time.py [--reps 10] [--workers 6] [--quick]
결과: analysis/output/s2/
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ANALYSIS = Path(__file__).resolve().parents[1]
if str(ANALYSIS) not in sys.path:
    sys.path.insert(0, str(ANALYSIS))

from params import load_params, route  # noqa: E402

OUT = ANALYSIS / "output" / "s2"
TIME_COLS = ["release_time", "arrive_time", "start_time", "end_time", "due_time"]
COMPONENTS = ["process", "in_process_down", "batch_forming", "queue"]
COMPONENT_LABELS = {"process": "가공", "in_process_down": "가공 중 고장", "batch_forming": "배치 대기",
                    "queue": "설비 대기"}


def load_lot_log(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"batch_id": "string"})
    for c in TIME_COLS:
        if c in df:
            df[c] = pd.to_datetime(df[c])
    return df


def to_hours(df: pd.DataFrame, origin: pd.Timestamp | None = None) -> pd.DataFrame:
    """시각 열을 origin 기준 시간(h)으로 바꾼 사본. origin이 없으면 가장 이른 투입 시각."""
    out = df.copy()
    if origin is None:
        origin = df["release_time"].min()
    for c in TIME_COLS:
        if c in out and np.issubdtype(out[c].dtype, np.datetime64):
            out[c] = (out[c] - origin).dt.total_seconds() / 3600.0
    return out


def batch_forming_wait(arrive: np.ndarray, start: np.ndarray, min_lots: int) -> np.ndarray:
    """배치 설비 대기 가운데 '대기 로트가 min_lots보다 적어 시작할 수 없던 시간'.

    대기열 로트 수 q(t) = 도착했지만 아직 시작하지 않은 로트 수. F(t) = ∫ 1[q < min_lots] dt를 만들고,
    로트마다 F(시작) − F(도착)을 돌려준다. 로트가 충분히 모였는데 설비가 바빠서(또는 고장으로) 기다린 시간은 빠진다.
    """
    t = np.concatenate([arrive, start])
    d = np.concatenate([np.ones(len(arrive)), -np.ones(len(start))])
    order = np.lexsort((d, t))            # 같은 시각이면 시작(−1)을 먼저 (적분에는 영향 없음)
    t, d = t[order], d[order]
    q = np.cumsum(d)                       # 각 사건 직후 대기열 로트 수
    below = (q[:-1] < min_lots).astype(float)
    F = np.concatenate([[0.0], np.cumsum(below * np.diff(t))])
    return np.interp(start, t, F) - np.interp(arrive, t, F)


def decompose_steps(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    """단계마다 가공·가공 중 고장·배치 대기·설비 대기 시간(h)을 붙인다. 시각 열은 시간(h) 숫자여야 한다."""
    cv = params.get("process_time_cv", 0.0)
    nominal = df["group"].map({g: s["process_min"] / 60.0 for g, s in params["groups"].items()})
    cap = nominal * (1.0 + math.sqrt(3.0) * cv)          # 처리 시간 변동의 상한
    out = df.copy()
    busy = out["end_time"] - out["start_time"]
    out["in_process_down"] = (busy - cap).clip(lower=0.0)
    out["process"] = busy - out["in_process_down"]
    wait = out["start_time"] - out["arrive_time"]
    out["wait"] = wait
    out["batch_forming"] = 0.0
    for g, spec in params["groups"].items():
        if "batch" not in spec:
            continue
        m = (out["group"] == g).to_numpy()
        if m.any():
            out.loc[m, "batch_forming"] = batch_forming_wait(out.loc[m, "arrive_time"].to_numpy(float),
                                                             out.loc[m, "start_time"].to_numpy(float),
                                                             spec["batch"]["min_lots"])
    out["batch_forming"] = np.minimum(out["batch_forming"], wait)
    out["queue"] = wait - out["batch_forming"]
    return out


def lot_cycle_times(steps: pd.DataFrame, n_steps: int) -> pd.DataFrame:
    """로트별 사이클 타임과 구성 요소 합. 모든 단계를 마친 로트만."""
    g = steps.groupby("lot_id")
    lots = g.agg(release=("release_time", "first"), finish=("end_time", "max"), n=("step", "count"),
                 **{c: (c, "sum") for c in COMPONENTS})
    lots = lots[lots["n"] == n_steps].drop(columns="n")
    lots["cycle_time"] = lots["finish"] - lots["release"]
    # 단계 사이 이동 시간은 0이라 구성 요소 합 = 사이클 타임 (검산)
    lots["unexplained"] = lots["cycle_time"] - lots[COMPONENTS].sum(axis=1)
    return lots


def window_lots(lots: pd.DataFrame, t0: float, t1: float) -> pd.DataFrame:
    """측정 구간 [t0, t1]에 투입되고 끝난 로트 (warm-up과 끝부분 제외)."""
    return lots[(lots["release"] >= t0) & (lots["finish"] <= t1)]


def x_factor(lots: pd.DataFrame, raw_process_h: float) -> float:
    return float(lots["cycle_time"].mean() / raw_process_h)


def step_table(steps: pd.DataFrame) -> pd.DataFrame:
    """단계(1~15)별 평균 구성 요소 (h)."""
    t = steps.groupby(["step", "group"], as_index=False)[COMPONENTS + ["wait"]].mean()
    return t.sort_values("step").reset_index(drop=True)


def group_table(steps: pd.DataFrame) -> pd.DataFrame:
    """그룹별 방문 1회 평균 구성 요소와 로트 하나가 그 그룹에서 보내는 총 대기 (방문 수 × 평균)."""
    visits = steps.groupby("group")["step"].nunique()
    t = steps.groupby("group")[COMPONENTS + ["wait"]].mean()
    t["visits_per_lot"] = visits
    t["wait_per_lot"] = t["wait"] * t["visits_per_lot"]
    return t.sort_values("wait_per_lot", ascending=False)


def time_average_count(start: np.ndarray, end: np.ndarray, t0: float, t1: float) -> float:
    """구간 [start, end)들이 [t0, t1]에서 겹치는 시간의 합 ÷ 구간 길이 = 시간 평균 개수."""
    s = np.clip(start, t0, t1)
    e = np.clip(end, t0, t1)
    return float(np.sum(np.maximum(0.0, e - s)) / (t1 - t0))


def littles_law_by_group(steps: pd.DataFrame, t0: float, t1: float) -> pd.DataFrame:
    """그룹마다 Little's Law 검증: 시간 평균 대기 로트 수 L 과 λ × W (λ: 시간당 도착, W: 평균 대기 h).

    대기열(도착→시작)과 그룹 전체(도착→끝) 두 가지로 본다. 도착 시각이 구간 안인 기록으로 λ·W를 구한다.
    """
    rows = []
    for g, d in steps.groupby("group"):
        inside = d[(d["arrive_time"] >= t0) & (d["arrive_time"] < t1)]
        lam = len(inside) / (t1 - t0)
        for kind, end_col in (("queue", "start_time"), ("system", "end_time")):
            L = time_average_count(d["arrive_time"].to_numpy(), d[end_col].to_numpy(), t0, t1)
            W = float((inside[end_col] - inside["arrive_time"]).mean())
            rows.append({"group": g, "kind": kind, "L_time_avg": L, "lambda_per_h": lam, "W_h": W,
                         "lambda_x_W": lam * W, "rel_error": (L - lam * W) / L if L > 0 else math.nan})
    return pd.DataFrame(rows)


def concentration(groups: pd.DataFrame) -> pd.DataFrame:
    """대기가 어디에 몰리는가: 그룹별 로트당 대기와 전체 대기 대비 비율 (내림차순)."""
    t = groups[["wait_per_lot"]].copy()
    t["share"] = t["wait_per_lot"] / t["wait_per_lot"].sum()
    return t.sort_values("share", ascending=False)


# ---- 실험 ----

def analyze_log(path: str | Path, params: dict, warmup_h: float, run_h: float) -> dict:
    """lot_log.csv 하나를 분석해 작은 표들을 돌려준다. 시각은 시뮬레이션 시작(첫 투입) 기준 시간(h)."""
    raw = load_lot_log(path)
    origin = pd.Timestamp("2026-01-01T00:00:00")
    steps = decompose_steps(to_hours(raw, origin), params)
    n_steps = len(route(params))
    t0, t1 = warmup_h, warmup_h + run_h
    lots = window_lots(lot_cycle_times(steps, n_steps), t0, t1)
    in_win = steps[steps["lot_id"].isin(lots.index)]
    rpt = sum(params["groups"][g]["process_min"] for g in route(params)) / 60.0
    comp = lots[COMPONENTS].mean()
    return {
        "lots": len(lots),
        "cycle_time_h": float(lots["cycle_time"].mean()),
        "x_factor": x_factor(lots, rpt),
        "max_unexplained_h": float(lots["unexplained"].abs().max()),
        "components": comp.to_dict(),
        "steps": step_table(in_win),
        "groups": group_table(in_win),
        "littles": littles_law_by_group(steps, t0, t1),
    }


def _run(job: dict) -> dict:
    from sim import SimConfig, simulate, write_lot_log

    cfg = SimConfig(seed=job["seed"], warmup_h=job["warmup_h"], run_h=job["run_h"], failures=job["failures"],
                    pm=job["pm"], log_lots=job["log"], lots_per_day=job.get("lots_per_day"))
    r, fab = simulate(job["params"], cfg)
    out = {k: job[k] for k in ("seed", "variant")} | {
        "cycle_time_h": r.cycle_time_h, "wip": r.wip,
        **{f"wait_h_{g}": w for g, w in r.mean_wait_h_by_group.items()}}
    if job["log"]:
        path = Path(job["raw_dir"]) / f"lot_log_seed{job['seed']}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        write_lot_log(fab, path)
        out["analysis"] = analyze_log(path, job["params"], job["warmup_h"], job["run_h"])
        out["sim_wip"] = r.wip
        out["sim_ct"] = r.cycle_time_h
    return out



def _mean_ci(values) -> tuple[float, float]:
    from sim import mean_ci

    return mean_ci([float(v) for v in values])


VARIANTS = {  # 반사실 비교: 이름 → (고장, PM)
    "기준": (True, True),
    "고장 없음": (False, True),
    "PM 없음": (True, False),
    "고장·PM 없음": (False, False),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    p = load_params()
    reps = 2 if args.quick else args.reps
    warmup_h, run_h = 30 * 24, (30 if args.quick else 180) * 24
    raw_dir = ANALYSIS / "output" / "raw" / "s2"
    jobs = [{"params": p, "seed": 1 + i, "warmup_h": warmup_h, "run_h": run_h, "variant": name,
             "failures": f, "pm": m, "log": name == "기준", "raw_dir": str(raw_dir)}
            for name, (f, m) in VARIANTS.items() for i in range(reps)]
    t0 = time.time()
    if args.workers <= 1:
        res = [_run(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            res = list(ex.map(_run, jobs, chunksize=1))
    print(f"== 시나리오 2: 시뮬레이션 {len(jobs)}회 (반복 {reps}, 측정 {run_h / 24:.0f}일), {time.time() - t0:.0f}초 ==")
    OUT.mkdir(parents=True, exist_ok=True)
    base = [r for r in res if r["variant"] == "기준"]
    an = [r["analysis"] for r in base]

    # 1) 로트 사이클 타임 분해 (반복 평균 ± CI)
    rows = []
    for c in COMPONENTS:
        m, h = _mean_ci([a["components"][c] for a in an])
        rows.append({"component": c, "label": COMPONENT_LABELS[c], "hours": m, "ci95": h})
    ct_m, ct_h = _mean_ci([a["cycle_time_h"] for a in an])
    for r in rows:
        r["share"] = r["hours"] / ct_m
    xf = _mean_ci([a["x_factor"] for a in an])
    pd.DataFrame(rows).round(4).to_csv(OUT / "ct_decomposition.csv", index=False)
    print(f"  사이클 타임 {ct_m:.2f} ± {ct_h:.2f}h, X-factor {xf[0]:.3f} ± {xf[1]:.3f}, "
          f"로그 검산 최대 오차 {max(a['max_unexplained_h'] for a in an):.2e}h, "
          f"SimPy 집계와 차이 {max(abs(r['analysis']['cycle_time_h'] - r['sim_ct']) for r in base):.3f}h")
    for r in rows:
        print(f"    {r['label']:<10}{r['hours']:>7.2f} ± {r['ci95']:.2f}h  ({r['share']:.1%})")

    # 2) 단계별·그룹별 대기 (반복 평균)
    steps = pd.concat([a["steps"] for a in an]).groupby(["step", "group"], as_index=False).mean()
    steps.round(4).to_csv(OUT / "wait_by_step.csv", index=False)
    groups = pd.concat([a["groups"] for a in an]).groupby(level=0).mean().sort_values("wait_per_lot", ascending=False)
    conc = concentration(groups)
    groups.join(conc["share"]).round(4).to_csv(OUT / "wait_by_group.csv")
    print("  그룹별 로트당 대기 (h, 전체 대기 대비):")
    for g, r in groups.iterrows():
        print(f"    {g:<11}방문당 {r['wait']:.2f}h × {int(r['visits_per_lot'])} = {r['wait_per_lot']:.2f}h "
              f"({conc.loc[g, 'share']:.1%}), 배치 대기 {r['batch_forming']:.2f}h, 가공 중 고장 {r['in_process_down']:.3f}h")

    # 3) Little's Law (그룹별)
    ll = pd.concat([a["littles"] for a in an]).groupby(["group", "kind"], as_index=False).mean()
    ll.round(4).to_csv(OUT / "littles_law_by_group.csv", index=False)
    print(f"  Little's Law 그룹별 최대 상대 오차: {ll['rel_error'].abs().max():.2%}")
    wip_log = ll[ll["kind"] == "system"]["L_time_avg"].sum()
    print(f"  그룹별 시스템 로트 수 합 {wip_log:.2f} vs SimPy WIP {np.mean([r['sim_wip'] for r in base]):.2f}")

    # 4) 반사실 비교: 대기 가운데 고장·PM 몫 (같은 시드끼리 짝지음)
    by = {(r["variant"], r["seed"]): r for r in res}
    cf = []
    for name in VARIANTS:
        for metric in ["cycle_time_h"] + [f"wait_h_{g}" for g in p["groups"]]:
            vals = [by[(name, 1 + i)][metric] for i in range(reps)]
            m, h = _mean_ci(vals)
            d, dh = _mean_ci([by[("기준", 1 + i)][metric] - by[(name, 1 + i)][metric] for i in range(reps)]) \
                if name != "기준" else (0.0, 0.0)
            cf.append({"variant": name, "metric": metric, "mean": m, "ci95": h, "reduction_vs_base": d,
                       "reduction_ci95": dh})
    cf = pd.DataFrame(cf)
    cf.round(4).to_csv(OUT / "counterfactual_downtime.csv", index=False)
    print("  반사실 비교 (사이클 타임, 기준 대비 감소):")
    for _, r in cf[cf["metric"] == "cycle_time_h"].iterrows():
        print(f"    {r['variant']:<10}{r['mean']:>7.2f} ± {r['ci95']:.2f}h  감소 {r['reduction_vs_base']:.2f} ± {r['reduction_ci95']:.2f}h")

    # 샘플 로그 (warm-up 직후 7일, 시드 1)
    sample = load_lot_log(raw_dir / "lot_log_seed1.csv")
    lo = pd.Timestamp("2026-01-01") + pd.Timedelta(hours=warmup_h)
    sample[(sample["start_time"] >= lo) & (sample["start_time"] < lo + pd.Timedelta(days=7))].to_csv(
        OUT / "lot_log_sample.csv", index=False, date_format="%Y-%m-%dT%H:%M:%S")
    plot(rows, steps, cf, p)
    print(f"결과: {OUT}")


def plot(rows, steps: pd.DataFrame, cf: pd.DataFrame, params: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, TEXT, TEXT_2, korean_font

    colors = {"process": "#257de0", "in_process_down": "#f47230", "batch_forming": "#00b894", "queue": "#f2a600"}
    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.8), dpi=120, gridspec_kw={"width_ratios": [3, 2]})
    x = steps["step"].to_numpy()
    bottom = np.zeros(len(x))
    for c in COMPONENTS:
        v = steps[c].to_numpy()
        ax1.bar(x, v, bottom=bottom, color=colors[c], edgecolor="white", linewidth=1, label=COMPONENT_LABELS[c])
        bottom += v
    ax1.set_ylim(0, bottom.max() * 1.2)
    ax1.set_xticks(x)
    ax1.set_xticklabels([f"{s}\n{g[:5]}" for s, g in zip(steps["step"], steps["group"])], fontsize=8)
    ax1.set_ylabel("단계당 평균 시간 (h)")
    ax1.set_title("단계별 사이클 타임 구성 (기준 22로트/일, 반복 평균)", color=TEXT, loc="left", fontsize=11)
    ax1.set_ylim(0, bottom.max() * 1.18)
    ax1.legend(frameon=False, labelcolor=TEXT, fontsize=9, ncol=4, loc="upper left")
    ax1.grid(True, axis="y", color=GRID, lw=0.8)
    ax1.set_axisbelow(True)

    ct = cf[cf["metric"] == "cycle_time_h"].reset_index(drop=True)
    y = np.arange(len(ct))[::-1]
    ax2.barh(y, ct["mean"], xerr=ct["ci95"], color="#257de0", edgecolor="white", height=0.6, capsize=3)
    for yi, (_, r) in zip(y, ct.iterrows()):
        ax2.annotate(f"{r['mean']:.1f}h", (r["mean"] + r["ci95"], yi), xytext=(6, 0), textcoords="offset points",
                     va="center", fontsize=9, color=TEXT)
    rpt = sum(params["groups"][g]["process_min"] for g in route(params)) / 60.0
    ax2.axvline(rpt, color=TEXT_2, lw=1, ls="--")
    ax2.annotate(f"순수 가공 {rpt:.1f}h", (rpt, y[-1] - 0.45), xytext=(-4, 0), textcoords="offset points",
                 ha="right", va="center", fontsize=8, color=TEXT_2)
    ax2.set_yticks(y)
    ax2.set_yticklabels(ct["variant"])
    ax2.set_xlabel("사이클 타임 (h, 평균 ± 95% CI)")
    ax2.set_title("고장·PM을 끄면 (같은 시드 반사실 비교)", color=TEXT, loc="left", fontsize=11)
    ax2.grid(True, axis="x", color=GRID, lw=0.8)
    ax2.set_axisbelow(True)
    fig.text(0.01, 0.01, "합성 데이터 (docs/FAB_MODEL.md). lot_log.csv에서 계산. 가공 중 고장 = 처리 시간 상한(+5%)을 넘은 가공 시간.",
             color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "ct_decomposition.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
