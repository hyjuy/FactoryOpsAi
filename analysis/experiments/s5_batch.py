"""시나리오 5: 세정(Clean) 배치 설비의 최소 배치 크기 (1~4로트) × 부하 비교.

실행 (저장소 루트에서): python analysis/experiments/s5_batch.py [--reps 10] [--quick] [--jobs 8]
결과: analysis/output/s5/ 의 s5_replications.csv, s5_summary.csv, s5_batch.png

- 최소 배치 1~4로트 (최대 4로트, 현재 기준 3로트)
- 부하: 현재 설비로 22·24로트/일, 시나리오 1의 증설안(Photo 5, Deposition 5, Etch 6대)으로 26·28로트/일
  (증설 뒤에는 Photo가 아니라 Clean이 다음 병목 후보가 된다)
- warm-up 30일 제외, 측정 180일, 반복마다 시드 1..N, FIFO, Q-time 투입 제어 없음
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

OUT = ANALYSIS / "output" / "s5"
EXPANDED = {"Photo": 5, "Deposition": 5, "Etch": 6}
CASES = [  # (이름, 하루 투입, 설비 대수 덮어쓰기)
    ("22 현재", 22, {}),
    ("24 현재", 24, {}),
    ("26 증설", 26, EXPANDED),
    ("28 증설", 28, EXPANDED),
]
BATCHES = (1, 2, 3, 4)
METRICS = [
    ("throughput_per_day", "처리량 (로트/일)", "{:.2f}"),
    ("cycle_time_h", "사이클 타임 (h)", "{:.1f}"),
    ("clean_wait_h", "세정 앞 대기 (h)", "{:.2f}"),
    ("mean_batch_size", "평균 배치 (로트)", "{:.2f}"),
    ("clean_batches_per_day", "세정 배치 (회/일)", "{:.1f}"),
    ("clean_utilization", "세정 가동률", "{:.1%}"),
    ("qtime_violation_rate", "Q-time 위반 비율", "{:.2%}"),
    ("on_time_rate", "납기 준수율", "{:.1%}"),
    ("wip", "WIP (로트)", "{:.1f}"),
]


def run_one(job: tuple) -> dict:
    case, load, tools, batch, seed, run_kw = job
    r, _ = simulate(load_params(), SimConfig(seed=seed, lots_per_day=load, tool_overrides=tools,
                                             clean_min_batch=batch, **run_kw))
    return {"case": case, "lots_per_day": load, "min_batch": batch, "seed": seed,
            "throughput_per_day": r.throughput_per_day, "cycle_time_h": r.cycle_time_h,
            "clean_wait_h": r.mean_wait_h_by_group["Clean"], "mean_batch_size": r.mean_batch_size,
            "clean_batches_per_day": 3 * r.throughput_per_day / r.mean_batch_size,   # 세정 방문 3회 ÷ 평균 배치
            "clean_utilization": r.utilization["Clean"], "qtime_violation_rate": r.qtime_violation_rate,
            "on_time_rate": r.on_time_rate, "wip": r.wip,
            "photo_utilization": r.utilization["Photo"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--quick", action="store_true", help="짧게 실행 (동작 확인용)")
    ap.add_argument("--jobs", type=int, default=None, help="병렬 프로세스 수 (기본: CPU 수)")
    ap.add_argument("--plot-only", action="store_true", help="s5_replications.csv로 요약과 그림만 다시 만든다")
    args = ap.parse_args()
    if args.plot_only:
        rows = read_replications()
        summary = summarize(rows)
        write_summary(summary)
        plot(summary)
        return
    reps = 2 if args.quick else args.reps
    run_kw = dict(warmup_h=30 * 24, run_h=(20 if args.quick else 180) * 24)
    OUT.mkdir(parents=True, exist_ok=True)

    jobs = [(case, load, tools, b, seed, run_kw) for case, load, tools in CASES for b in BATCHES
            for seed in range(1, reps + 1)]
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.jobs) as ex:
        rows = list(ex.map(run_one, jobs, chunksize=2))
    print(f"{len(jobs)}회 실행, {time.time() - t0:.0f}초 (warm-up {run_kw['warmup_h'] / 24:.0f}일 제외, "
          f"측정 {run_kw['run_h'] / 24:.0f}일, 설정마다 {reps}회 반복)")

    with open(OUT / "s5_replications.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.5f}" if isinstance(v, float) else v) for k, v in r.items()})

    summary = summarize(rows)
    write_summary(summary)

    for case, _, _ in CASES:
        print(f"\n== {case} ==")
        print(f"{'최소 배치':<6}" + "".join(f"{name:>24}" for _, name, _ in METRICS))
        for s in summary:
            if s["case"] != case:
                continue
            cells = "".join(f"{(fmt.format(s[k]) + ' ± ' + fmt.format(s[k + '_ci95'])):>24}" for k, _, fmt in METRICS)
            print(f"{s['min_batch']:<6}{cells}")
    plot(summary)
    print(f"\n결과: {OUT}")


def read_replications() -> list[dict]:
    with open(OUT / "s5_replications.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in list(r):
            if k in ("lots_per_day", "min_batch", "seed"):
                r[k] = int(r[k])
            elif k != "case":
                r[k] = float(r[k])
        r.setdefault("clean_batches_per_day", 3 * r["throughput_per_day"] / r["mean_batch_size"])
    return rows


def summarize(rows: list[dict]) -> list[dict]:
    summary = []
    for case, load, _ in CASES:
        for b in BATCHES:
            rs = [r for r in rows if r["case"] == case and r["min_batch"] == b]
            s = {"case": case, "lots_per_day": load, "min_batch": b, "reps": len(rs)}
            for key, _, _ in METRICS:
                m, h = mean_ci([r[key] for r in rs])
                s[key], s[key + "_ci95"] = m, h
            summary.append(s)
    return summary


def write_summary(summary: list[dict]) -> None:
    with open(OUT / "s5_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        w.writeheader()
        for s in summary:
            w.writerow({k: (f"{v:.5f}" if isinstance(v, float) else v) for k, v in s.items()})


def plot(summary: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, SERIES, TEXT, TEXT_2, korean_font

    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    panels = [("cycle_time_h", "사이클 타임 (h)", 1), ("clean_wait_h", "세정 앞 대기 (h, 방문당)", 1),
              ("clean_utilization", "세정 가동률 (%)", 100), ("clean_batches_per_day", "세정 배치 횟수 (회/일)", 1)]
    colors = SERIES + ["#8c5cd6"]
    fig, axes = plt.subplots(2, 2, figsize=(9, 7), dpi=110)
    for ax, (key, label, scale) in zip(axes.flat, panels):
        for i, (case, _, _) in enumerate(CASES):
            ss = [s for s in summary if s["case"] == case]
            k = scale
            ax.errorbar([s["min_batch"] for s in ss], [s[key] * k for s in ss],
                        yerr=[s[key + "_ci95"] * k for s in ss], color=colors[i], lw=2, marker="o", ms=6,
                        mec="white", capsize=3, label=f"{case.split()[0]}로트/일 ({case.split()[1]})")
        ax.set_xticks(BATCHES)
        ax.set_xlabel("세정 최소 배치 (로트)")
        ax.set_ylabel(label)
        ax.grid(True, color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    axes[1, 1].legend(frameon=False, loc="lower left", labelcolor=TEXT, fontsize=8)
    fig.suptitle("세정 최소 배치 크기와 부하 (평균 ± 95% CI)", color=TEXT, x=0.02, ha="left", fontsize=12)
    fig.tight_layout()
    fig.savefig(OUT / "s5_batch.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
