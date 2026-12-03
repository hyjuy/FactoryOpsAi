"""시나리오 1: 투입량과 증설 조합별 사이클 타임을 시뮬레이션으로 구한다.

4단계의 결론(증설 대수와 순서)은 손계산 가동률로 정했고, 사이클 타임은 대기행렬 근사식(Kingman)으로 냈다.
근사식은 기준점에서 시뮬레이션보다 약 1.8배 비관적이므로, 결정에 쓰는 사이클 타임은 이 실험의 값으로 바꾼다.

실행 (저장소 루트에서): python analysis/experiments/s1_capacity_sim.py [--reps 10] [--workers 6] [--quick]
결과: analysis/output/s1/ 의 capacity_sim_grid.csv, capacity_sim_reps.csv, capacity_sim_curve.png

이 모듈의 실행 함수(run_one, run_jobs, paired_diff)는 민감도 분석(sensitivity.py)에서도 쓴다.
"""
from __future__ import annotations

import argparse
import copy
import csv
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ANALYSIS = Path(__file__).resolve().parents[1]
if str(ANALYSIS) not in sys.path:
    sys.path.insert(0, str(ANALYSIS))

from capacity import utilization  # noqa: E402
from params import load_params  # noqa: E402
from sim import SimConfig, mean_ci, simulate  # noqa: E402

OUT = ANALYSIS / "output" / "s1"
RAW_PROCESS_H = 15.5

# 증설 조합: 이름 → 그룹별 추가 대수
CONFIGS: dict[str, dict[str, int]] = {
    "현재": {},
    "Photo+1": {"Photo": 1},
    "Photo+1·Etch+1": {"Photo": 1, "Etch": 1},
    "Photo+1·Dep+1": {"Photo": 1, "Deposition": 1},
    "Photo+1·Dep+1·Etch+1": {"Photo": 1, "Deposition": 1, "Etch": 1},
}
STARTS = [22, 23, 24, 25, 26, 27]


def variant(params: dict, starts: float | None = None, add: dict[str, int] | None = None) -> dict:
    """투입량과 그룹별 추가 대수를 바꾼 파라미터 사본. 원본은 바꾸지 않는다."""
    p = copy.deepcopy(params)
    if starts is not None:
        p["release"]["lots_per_day"] = starts
    for g, n in (add or {}).items():
        p["groups"][g]["tools"] += n
    return p


def hand_utilization(params: dict) -> dict[str, float]:
    """손계산 가동률 (Clean은 최소 배치로 계산해 보수적으로 본다)."""
    s = params["release"]["lots_per_day"]
    out = {}
    for g, spec in params["groups"].items():
        batch = spec["batch"]["min_lots"] if "batch" in spec else None
        out[g] = utilization(params, g, s, batch_lots=batch)
    return out


def is_stable(params: dict, limit: float = 0.97) -> bool:
    """Clean을 뺀 모든 그룹의 손계산 가동률이 limit 미만인가. 넘으면 대기열이 끝없이 늘어 평균이 의미가 없다.

    Clean은 대기 로트가 많으면 배치가 커져 처리 능력이 늘어나므로 최소 배치 기준으로 막지 않는다.
    """
    return all(u < limit for g, u in hand_utilization(params).items() if "batch" not in params["groups"][g])


def run_one(job: dict) -> dict:
    """시뮬레이션 1회. job: {"params", "seed", "warmup_h", "run_h", 그 밖의 태그}. 결과는 작은 dict로 돌려준다."""
    p = job["params"]
    cfg = SimConfig(seed=job["seed"], warmup_h=job["warmup_h"], run_h=job["run_h"])
    r, _ = simulate(p, cfg)
    row = {k: v for k, v in job.items() if k not in ("params",)}
    row.update({
        "throughput_per_day": r.throughput_per_day,
        "cycle_time_h": r.cycle_time_h,
        "x_factor": r.cycle_time_h / RAW_PROCESS_H,
        "wip": r.wip,
        "mean_clean_batch": r.mean_batch_size,
        "qtime_violation_rate": r.qtime_violations / max(1, r.qtime_checks),
    })
    for g in p["groups"]:
        row[f"util_{g}"] = r.utilization[g]
        row[f"wait_h_{g}"] = r.mean_wait_h_by_group[g]
    return row


def run_jobs(jobs: list[dict], workers: int = 1) -> list[dict]:
    """작업 목록을 순서대로(workers=1) 또는 여러 프로세스로 실행한다. 결과 순서는 jobs와 같다."""
    if workers <= 1:
        return [run_one(j) for j in jobs]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(run_one, jobs, chunksize=1))


def paired_diff(a: list[float], b: list[float]) -> tuple[float, float]:
    """같은 시드끼리 짝지은 차이 a − b의 평균과 95% 신뢰구간 반폭 (공통 난수)."""
    if len(a) != len(b):
        raise ValueError("짝지을 결과의 개수가 다르다")
    return mean_ci([x - y for x, y in zip(a, b)])


def summarize(rows: list[dict], keys: tuple[str, ...], metrics: list[str]) -> list[dict]:
    """keys로 묶어 지표마다 평균과 95% CI 반폭을 낸다. 묶음 순서는 처음 나온 순서."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault(tuple(r[k] for k in keys), []).append(r)
    out = []
    for key, rs in groups.items():
        s = dict(zip(keys, key))
        s["reps"] = len(rs)
        for m in metrics:
            mean, half = mean_ci([r[m] for r in rs])
            s[m] = mean
            s[f"{m}_ci95"] = half
        out.append(s)
    return out


def write_csv(path: Path, rows: list[dict], digits: int = 4) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys())
    for r in rows[1:]:
        fields += [k for k in r if k not in fields]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, digits) if isinstance(v, float) and not math.isnan(v) else v)
                        for k, v in r.items()})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--quick", action="store_true", help="짧게 실행 (동작 확인용)")
    args = ap.parse_args()
    p = load_params()
    run_h = (30 if args.quick else 180) * 24
    reps = 2 if args.quick else args.reps

    jobs, skipped = [], []
    for s in STARTS:
        for name, add in CONFIGS.items():
            pv = variant(p, s, add)
            if not is_stable(pv):
                skipped.append((s, name))
                continue
            for i in range(reps):
                # 같은 투입량에서는 조합끼리 같은 시드를 써서 차이를 짝지어 비교한다
                jobs.append({"params": pv, "seed": 1 + i, "warmup_h": 30 * 24, "run_h": run_h,
                             "starts": s, "config": name})
    t0 = time.time()
    rows = run_jobs(jobs, args.workers)
    elapsed = time.time() - t0
    print(f"== 시나리오 1 시뮬레이션: {len(jobs)}회 (반복 {reps}, 측정 {run_h / 24:.0f}일), {elapsed:.0f}초 ==")
    if skipped:
        print("  불안정(손계산 가동률 97% 이상)이라 건너뜀:", ", ".join(f"{s}로트·{n}" for s, n in skipped))

    groups = list(p["groups"])
    metrics = (["throughput_per_day", "cycle_time_h", "x_factor", "wip", "qtime_violation_rate", "mean_clean_batch"]
               + [f"util_{g}" for g in groups] + [f"wait_h_{g}" for g in groups])
    grid = summarize(rows, ("starts", "config"), metrics)
    for g in grid:
        g["hand_util_max_group"] = max(hand_utilization(variant(p, g["starts"], CONFIGS[g["config"]])).items(),
                                       key=lambda kv: kv[1])[0]
    OUT.mkdir(parents=True, exist_ok=True)
    write_csv(OUT / "capacity_sim_grid.csv", grid)
    write_csv(OUT / "capacity_sim_reps.csv", [{k: v for k, v in r.items() if k != "warmup_h"} for r in rows])

    # 짝지은 비교: 같은 투입량에서 증설 효과 (사이클 타임 감소, 시간)
    by = {(r["starts"], r["config"], r["seed"]): r for r in rows}
    pairs = []
    for s in STARTS:
        for a, b in [("현재", "Photo+1"), ("Photo+1", "Photo+1·Dep+1"), ("Photo+1", "Photo+1·Etch+1"),
                     ("Photo+1·Dep+1", "Photo+1·Dep+1·Etch+1")]:
            ra = [by[(s, a, i + 1)]["cycle_time_h"] for i in range(reps) if (s, a, i + 1) in by]
            rb = [by[(s, b, i + 1)]["cycle_time_h"] for i in range(reps) if (s, b, i + 1) in by]
            if len(ra) == len(rb) == reps:
                m, h = paired_diff(ra, rb)
                pairs.append({"starts": s, "from": a, "to": b, "ct_reduction_h": m, "ct_reduction_ci95": h})
    write_csv(OUT / "capacity_sim_pairs.csv", pairs)

    print(f"  {'투입':>4} {'조합':<22}{'CT (h)':>14}{'X':>6}{'WIP':>7}{'Q-time':>8}  가동률 최대")
    for g in grid:
        top = max(groups, key=lambda k: g[f"util_{k}"])
        print(f"  {g['starts']:>4} {g['config']:<22}{g['cycle_time_h']:>8.1f} ± {g['cycle_time_h_ci95']:<4.1f}"
              f"{g['x_factor']:>6.2f}{g['wip']:>7.1f}{g['qtime_violation_rate']:>8.1%}  {top} {g[f'util_{top}']:.1%}")
    print("  짝지은 비교 (CT 감소, 시간):")
    for r in pairs:
        print(f"    {r['starts']}로트: {r['from']} → {r['to']}: {r['ct_reduction_h']:.1f} ± {r['ct_reduction_ci95']:.1f}")
    plot(grid)
    print(f"결과: {OUT}")


def plot(grid: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, TEXT, TEXT_2, korean_font

    series = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]  # dataviz 기본 팔레트 1~5번 (고정 순서)
    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=120)
    for color, name in zip(series, CONFIGS):
        pts = [g for g in grid if g["config"] == name]
        if not pts:
            continue
        xs = [g["starts"] for g in pts]
        ax.errorbar(xs, [g["cycle_time_h"] for g in pts], yerr=[g["cycle_time_h_ci95"] for g in pts],
                    color=color, lw=2, marker="o", ms=6, mec="white", capsize=3, label=name)
    ax.axhline(RAW_PROCESS_H, color=TEXT_2, lw=1, ls="--")
    ax.annotate("순수 가공 시간 15.5h", (STARTS[0], RAW_PROCESS_H), xytext=(0, -14), textcoords="offset points",
                color=TEXT_2, fontsize=9)
    ax.set_xlabel("하루 투입 (로트)")
    ax.set_ylabel("사이클 타임 (시간, 평균 ± 95% CI)")
    ax.set_title("증설 조합별 사이클 타임 (SimPy, 반복 평균)", color=TEXT, loc="left", fontsize=11)
    ax.set_ylim(0, None)
    ax.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper left", labelcolor=TEXT, fontsize=9)
    fig.text(0.01, 0.01, "합성 파라미터(docs/FAB_MODEL.md). 손계산 가동률 97% 이상인 조합은 불안정이라 제외.",
             color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "capacity_sim_curve.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
