"""시나리오 4: 디스패칭 규칙(FIFO·EDD·CR·CR+증착 FIFO) × Q-time 투입 제어(끔·켬) 비교 (로드맵 10단계).

실행 (저장소 루트에서): python analysis/experiments/s4_dispatching.py [--reps 20] [--quick] [--jobs 8]
결과: analysis/output/s4/ 의 s4_replications.csv, s4_summary.csv, s4_dispatching.png

- 부하: 기준 22로트/일(Photo 가동률 86%), 높은 부하 24로트/일(94%)
- warm-up 30일 제외, 측정 180일, 반복마다 시드 1..N (설정끼리 같은 시드)
- 지표: Q-time 위반 비율, 처리량, 사이클 타임(평균·표준편차), 납기 준수율, 평균 납기 지연, WIP, 세정 앞 대기
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from params import load_params  # noqa: E402
from sim import SimConfig, mean_ci, simulate  # noqa: E402

OUT = ANALYSIS / "output" / "s4"
LOADS = (22, 24)
# (표시 이름, 기본 규칙, 그룹별 규칙). 혼합 규칙: 납기는 CR로 지키고, Q-time이 걸린 증착 앞에서만 오래 기다린 로트 먼저
RULES = [("FIFO", "FIFO", {}), ("EDD", "EDD", {}), ("CR", "CR", {}), ("CR+증착FIFO", "CR", {"Deposition": "FIFO"})]
METRICS = [  # (열 이름, 표시 이름, 형식)
    ("qtime_violation_rate", "Q-time 위반 비율", "{:.2%}"),
    ("throughput_per_day", "처리량 (로트/일)", "{:.2f}"),
    ("cycle_time_h", "사이클 타임 (h)", "{:.1f}"),
    ("cycle_time_std_h", "사이클 타임 표준편차 (h)", "{:.1f}"),
    ("on_time_rate", "납기 준수율", "{:.1%}"),
    ("mean_tardiness_h", "평균 납기 지연 (h)", "{:.2f}"),
    ("wip", "WIP (로트)", "{:.1f}"),
    ("clean_wait_h", "세정 앞 대기 (h)", "{:.2f}"),
    ("deposition_wait_h", "증착 앞 대기 (h)", "{:.2f}"),
]


def run_one(job: tuple) -> dict:
    load, (rule, base, overrides), gating, seed, run_kw = job
    r, _ = simulate(load_params(), SimConfig(seed=seed, lots_per_day=load, dispatch_rule=base,
                                             dispatch_overrides=overrides, qtime_gating=gating, **run_kw))
    return {"lots_per_day": load, "rule": rule, "gating": gating, "seed": seed,
            "qtime_checks": r.qtime_checks, "qtime_violations": r.qtime_violations,
            "qtime_violation_rate": r.qtime_violation_rate, "throughput_per_day": r.throughput_per_day,
            "cycle_time_h": r.cycle_time_h, "cycle_time_std_h": r.cycle_time_std_h,
            "on_time_rate": r.on_time_rate, "mean_tardiness_h": r.mean_tardiness_h, "wip": r.wip,
            "clean_wait_h": r.mean_wait_h_by_group["Clean"],
            "deposition_wait_h": r.mean_wait_h_by_group["Deposition"],
            "photo_utilization": r.utilization["Photo"]}


def configs():
    for load in LOADS:
        for gating in (False, True):
            for rule in RULES:
                yield load, rule, gating


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=20)
    ap.add_argument("--quick", action="store_true", help="짧게 실행 (동작 확인용)")
    ap.add_argument("--jobs", type=int, default=None, help="병렬 프로세스 수 (기본: CPU 수)")
    ap.add_argument("--plot-only", action="store_true", help="s4_summary.csv로 그림만 다시 그린다")
    args = ap.parse_args()
    if args.plot_only:
        plot(read_summary())
        return
    reps = 2 if args.quick else args.reps
    run_kw = dict(warmup_h=30 * 24, run_h=(20 if args.quick else 180) * 24)
    OUT.mkdir(parents=True, exist_ok=True)

    jobs = [(load, rule, gating, seed, run_kw) for load, rule, gating in configs() for seed in range(1, reps + 1)]
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.jobs) as ex:
        rows = list(ex.map(run_one, jobs, chunksize=2))
    print(f"{len(jobs)}회 실행, {time.time() - t0:.0f}초 (warm-up {run_kw['warmup_h'] / 24:.0f}일 제외, "
          f"측정 {run_kw['run_h'] / 24:.0f}일, 설정마다 {reps}회 반복)")

    with open(OUT / "s4_replications.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.5f}" if isinstance(v, float) else v) for k, v in r.items()})

    summary = []
    for load, rule, gating in configs():
        rs = [r for r in rows if (r["lots_per_day"], r["rule"], r["gating"]) == (load, rule[0], gating)]
        s = {"lots_per_day": load, "rule": rule[0], "gating": gating, "reps": len(rs)}
        for key, _, _ in METRICS:
            m, h = mean_ci([r[key] for r in rs])
            s[key], s[key + "_ci95"] = m, h
        summary.append(s)
    with open(OUT / "s4_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        w.writeheader()
        for s in summary:
            w.writerow({k: (f"{v:.5f}" if isinstance(v, float) else v) for k, v in s.items()})

    for load in LOADS:
        print(f"\n== {load}로트/일 ==")
        print(f"{'규칙':<12}{'제어':<5}" + "".join(f"{name:>26}" for _, name, _ in METRICS[:6]))
        for s in summary:
            if s["lots_per_day"] != load:
                continue
            cells = "".join(f"{(fmt.format(s[k]) + ' ± ' + fmt.format(s[k + '_ci95'])):>26}" for k, _, fmt in METRICS[:6])
            print(f"{s['rule']:<12}{'켬' if s['gating'] else '끔':<5}{cells}")
    plot(summary)
    print(f"\n결과: {OUT}")


def read_summary() -> list[dict]:
    with open(OUT / "s4_summary.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["lots_per_day"] = int(r["lots_per_day"])
        r["gating"] = r["gating"] == "True"
        for k in list(r):
            if k not in ("rule", "gating", "lots_per_day"):
                r[k] = float(r[k])
    return rows


def plot(summary: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    from run_capacity import GRID, SERIES, TEXT, TEXT_2, korean_font

    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    panels = [("qtime_violation_rate", "Q-time 위반 비율 (%)", 100), ("on_time_rate", "납기 준수율 (%)", 100),
              ("cycle_time_h", "사이클 타임 (h)", 1), ("throughput_per_day", "처리량 (로트/일)", 1)]
    fig, axes = plt.subplots(len(panels), len(LOADS), figsize=(10, 10), dpi=110, sharex=True)
    names = [r[0] for r in RULES]
    x = np.arange(len(names))
    width = 0.36
    for col, load in enumerate(LOADS):
        for row, (key, label, scale) in enumerate(panels):
            ax = axes[row, col]
            for j, gating in enumerate((False, True)):
                ss = [next(s for s in summary if (s["lots_per_day"], s["rule"], s["gating"]) == (load, r, gating))
                      for r in names]
                ax.bar(x + (j - 0.5) * width, [s[key] * scale for s in ss], width * 0.94,
                       yerr=[s[key + "_ci95"] * scale for s in ss], color=SERIES[j], capsize=3,
                       error_kw={"ecolor": TEXT_2, "lw": 1}, label="Q-time 투입 제어 " + ("켬" if gating else "끔"))
            ax.set_xticks(x, names, fontsize=8)
            ax.grid(True, axis="y", color=GRID, lw=0.8)
            ax.set_axisbelow(True)
            if col == 0:
                ax.set_ylabel(label)
            if row == 0:
                ax.set_title(f"{load}로트/일", color=TEXT, loc="left", fontsize=11)
            if key == "throughput_per_day":
                ax.set_ylim(load - 1.5, load + 0.5)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, loc="upper right", ncol=2, labelcolor=TEXT, fontsize=9)
    fig.suptitle("디스패칭 규칙 × Q-time 투입 제어 (평균 ± 95% CI)", color=TEXT, x=0.02, ha="left", fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(OUT / "s4_dispatching.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
