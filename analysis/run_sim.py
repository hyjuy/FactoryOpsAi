"""SimPy 기본 시뮬레이션을 여러 번 반복하고 손계산·근사식과 비교한다.

실행 (저장소 루트에서): python analysis/run_sim.py [--reps 10] [--curve-reps 5] [--quick]
결과: analysis/output/ 의 sim_*.csv, e10_*.csv, sim_vs_approx.png
       (시드 1의 전체 로그 e10_state_log, maintenance_log, lot_log는 analysis/output/raw/ 에 쓰고 커밋하지 않는다)
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capacity import capacity_table, utilization  # noqa: E402
from opcurve import estimate, with_starts  # noqa: E402
from params import availability, load_params  # noqa: E402
from run_capacity import GRID, SERIES, TEXT, TEXT_2, korean_font  # noqa: E402
from sim import E10_STATES, SimConfig, mean_ci, simulate, write_logs, write_state_log  # noqa: E402

OUT = Path(__file__).resolve().parent / "output"


def replicate(params: dict, reps: int, base_seed: int, **cfg_kw):
    results, first_fab = [], None
    log_first = cfg_kw.pop("log_first", False)
    for i in range(reps):
        log = i == 0 and log_first
        cfg = SimConfig(seed=base_seed + i, log_states=log, log_lots=log, log_maintenance=log, **cfg_kw)
        r, fab = simulate(params, cfg)
        results.append(r)
        if i == 0:
            first_fab = fab
    return results, first_fab


def ci_str(values, fmt="{:.3f}") -> str:
    m, h = mean_ci(values)
    return f"{fmt.format(m)} ± {fmt.format(h)}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--curve-reps", type=int, default=5)
    ap.add_argument("--quick", action="store_true", help="짧게 실행 (동작 확인용)")
    args = ap.parse_args()
    p = load_params()
    OUT.mkdir(exist_ok=True)
    (OUT / "raw").mkdir(exist_ok=True)
    run_kw = dict(warmup_h=30 * 24, run_h=(30 if args.quick else 180) * 24)
    base = p["release"]["lots_per_day"]

    t0 = time.time()
    results, fab = replicate(p, args.reps, 1, log_first=True, **run_kw)
    print(f"== 기준 {base}로트/일, 반복 {args.reps}회 (warm-up {run_kw['warmup_h'] / 24:.0f}일 제외, "
          f"측정 {run_kw['run_h'] / 24:.0f}일), {time.time() - t0:.0f}초 ==")

    # 반복별 결과
    with open(OUT / "sim_replications.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        groups = list(p["groups"])
        w.writerow(["seed", "throughput_per_day", "cycle_time_h", "wip", "th_x_ct", "mean_clean_batch",
                    "qtime_checks", "qtime_violations"] + [f"util_{g}" for g in groups])
        for r in results:
            w.writerow([r.seed, f"{r.throughput_per_day:.3f}", f"{r.cycle_time_h:.3f}", f"{r.wip:.3f}",
                        f"{r.littles_wip:.3f}", f"{r.mean_batch_size:.3f}", r.qtime_checks, r.qtime_violations]
                       + [f"{r.utilization[g]:.4f}" for g in groups])

    # 검증: 손계산 / 근사식 대비
    approx = estimate(p)
    batch = mean_ci([r.mean_batch_size for r in results])[0]
    rows = []

    def add(metric, hand, sim_vals, note=""):
        m, h = mean_ci(sim_vals)
        rows.append({"metric": metric, "hand_or_approx": f"{hand:.4f}" if hand is not None else "",
                     "sim_mean": f"{m:.4f}", "sim_ci95": f"{h:.4f}", "note": note})
        hand_s = f"{hand:.3f}" if hand is not None else "-"
        print(f"  {metric:<34}{hand_s:>10}   {m:.3f} ± {h:.3f}  {note}")

    print(f"  {'지표':<34}{'손계산':>10}   시뮬레이션 (95% CI)")
    add("throughput_per_day", base, [r.throughput_per_day for r in results], "투입 = 산출")
    for c in capacity_table(p):
        if c.group == "Clean":
            hand = utilization(p, "Clean", base, batch_lots=batch)
            note = f"관측 평균 배치 {batch:.2f}로트로 계산"
        else:
            hand, note = c.utilization, ""
        add(f"utilization_{c.group}", hand, [r.utilization[c.group] for r in results], note)
    for g, spec in p["groups"].items():
        add(f"availability_{g}", availability(spec), [r.availability[g] for r in results])
    add("wip_lots (Little: TH×CT)", None, [r.wip for r in results])
    add("th_x_ct_lots", None, [r.littles_wip for r in results], "WIP와 같아야 함")
    add("cycle_time_h", approx.cycle_time_min / 60, [r.cycle_time_h for r in results], "근사식(Kingman) 대비")
    add("x_factor", approx.x_factor, [r.cycle_time_h * 60 / approx.raw_process_time_min for r in results])
    for g in p["groups"]:
        add(f"wait_h_{g}", approx.groups[g].wait_min / 60, [r.mean_wait_h_by_group[g] for r in results],
            "방문 1회 평균 대기")
    add("qtime_violation_rate", None, [r.qtime_violations / max(1, r.qtime_checks) for r in results],
        "Clean→Deposition 4h 초과 비율")
    with open(OUT / "sim_validation.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # E10 상태 요약 (그룹별 시간 비율, 반복 평균)
    with open(OUT / "e10_state_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group", "state", "fraction_mean", "fraction_ci95"])
        for g in p["groups"]:
            for s in E10_STATES:
                m, h = mean_ci([r.state_fraction[g][s] for r in results])
                w.writerow([g, s, f"{m:.4f}", f"{h:.4f}"])
    wu = run_kw["warmup_h"]
    n_sample = write_state_log(fab, OUT / "e10_state_log_sample.csv", from_h=wu, until_h=wu + 7 * 24)
    n_all = write_logs(fab, OUT / "raw", from_h=wu, suffix="_seed1")
    print(f"\nE10 상태 로그: 샘플 7일 {n_sample}행. 전체 로그 (raw/): "
          + ", ".join(f"{k} {v}행" for k, v in n_all.items()))

    # 투입량별 시뮬레이션 사이클 타임 대 근사식
    curve = []
    for s in [16, 18, 20, 22, 23, 24]:
        ps = with_starts(p, s)
        rs, _ = replicate(ps, args.curve_reps, 101, **run_kw)
        m, h = mean_ci([r.cycle_time_h for r in rs])
        u = estimate(ps).bottleneck.utilization
        curve.append({"starts_per_day": s, "photo_util": round(u, 4), "sim_ct_h": round(m, 2),
                      "sim_ct_ci95": round(h, 2), "approx_ct_h": round(estimate(ps).cycle_time_min / 60, 2),
                      "sim_wip": round(mean_ci([r.wip for r in rs])[0], 2),
                      "sim_qtime_violation_rate": round(mean_ci([r.qtime_violations / max(1, r.qtime_checks)
                                                                 for r in rs])[0], 4)})
        print(f"  {s}로트/일 (Photo {u:.1%}): 시뮬레이션 {m:.1f} ± {h:.1f}h, 근사식 {curve[-1]['approx_ct_h']}h, "
              f"Q-time 위반 {curve[-1]['sim_qtime_violation_rate']:.1%}")
    with open(OUT / "sim_operating_curve.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(curve[0].keys()))
        w.writeheader()
        w.writerows(curve)
    plot(curve)
    print(f"\n총 {time.time() - t0:.0f}초. 결과: {OUT}")


def plot(curve: list[dict]) -> None:
    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    fig, ax = plt.subplots(figsize=(7.5, 4.6), dpi=120)
    x = [c["photo_util"] * 100 for c in curve]
    ax.plot(x, [c["approx_ct_h"] for c in curve], color=SERIES[1], lw=2, marker="o", ms=6, mec="white",
            label="근사식 (Kingman G/G/m)")
    ax.errorbar(x, [c["sim_ct_h"] for c in curve], yerr=[c["sim_ct_ci95"] for c in curve], color=SERIES[0],
                lw=2, marker="o", ms=6, mec="white", capsize=3, label="SimPy 시뮬레이션 (95% CI)")
    ax.axhline(15.5, color=TEXT_2, lw=1, ls="--")
    ax.annotate("순수 가공 시간 15.5h", (x[-1], 15.5), xytext=(0, -14), textcoords="offset points",
                color=TEXT_2, fontsize=9, ha="right")
    ax.set_xlabel("병목(Photo) 가동률 (%)")
    ax.set_ylabel("사이클 타임 (시간)")
    ax.set_title("사이클 타임: 시뮬레이션과 근사식", color=TEXT, loc="left", fontsize=11)
    ax.set_ylim(0, None)
    ax.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper left", labelcolor=TEXT)
    fig.tight_layout()
    fig.savefig(OUT / "sim_vs_approx.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
