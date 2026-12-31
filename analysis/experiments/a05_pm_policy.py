"""A05: Etch·Deposition의 PM을 날짜로 잡을 때와 처리 웨이퍼 수로 잡을 때 비교.

실행 (저장소 루트에서): python analysis/experiments/a05_pm_policy.py
결과: analysis/output/a05/ 의 runs.csv, summary.csv

가정과 근거는 docs/scenarios/A05_ASSUMPTIONS.md. quality 조건, 예열 30일 뒤 182일, 시드 1..30, 같은 시드끼리 비교.
"""
from __future__ import annotations

import csv
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from params import load_params  # noqa: E402
from sim import PREVENTIVE, SCHEDULED_DOWN, SimConfig, mean_ci, simulate  # noqa: E402

OUT = ANALYSIS / "output" / "a05"
SEEDS = range(1, 31)
WARMUP_D, RUN_D = 30, 182
GROUPS = ["Etch", "Deposition"]
URGENT_AT_H = (WARMUP_D + 10) * 24
BASE = "calendar_w0"
POLICIES = {f"{t}_w{int(w * 100)}": {"groups": GROUPS, "trigger": t, "window": w}
            for t in ("calendar", "count") for w in (0.0, 0.1)}
POLICIES |= {f"{name}_spread": p | {"spread": 0.2} for name, p in POLICIES.items() if name.endswith("w10")}
CASES = {"load22": {"lots_per_day": 22}, "load24": {"lots_per_day": 24},
         "urgent22": {"lots_per_day": 22, "urgent_lots": 5, "urgent_at_h": URGENT_AT_H, "urgent_first": True}}


def run(job: tuple[str, str, int]) -> dict:
    case, policy, seed = job
    cfg = SimConfig(seed=seed, warmup_h=WARMUP_D * 24, run_h=RUN_D * 24, quality=True, log_maintenance=True,
                    pm_policy=POLICIES[policy], **CASES[case])
    res, fab = simulate(load_params(), cfg)
    pms = [r for r in fab.maintenance_log if r[2] == PREVENTIVE and r[1] in GROUPS and r[5] >= cfg.warmup_min]
    row = {"case": case, "policy": policy, "seed": seed,
           "pm_count": len(pms), "pm_hours": sum(r[6] - r[5] for r in pms) / 60.0}
    for g in GROUPS:
        row[f"{g.lower()}_pm_share"] = res.state_fraction[g][SCHEDULED_DOWN]
        row[f"{g.lower()}_wait_h"] = res.mean_wait_h_by_group[g]
    row |= {"throughput_per_day": res.throughput_per_day, "wip": res.wip, "cycle_time_h": res.cycle_time_h,
            "on_time": res.on_time_rate, "qtime_violation_rate": res.qtime_violation_rate}
    urgent = [(l.finish - l.release) / 60.0 for l in fab.lots if l.urgent and l.finish is not None and not l.scrapped]
    row["urgent_ct_h"] = float(np.mean(urgent)) if urgent else math.nan
    return row


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [(c, p, s) for c in CASES for p in POLICIES for s in SEEDS]
    with ProcessPoolExecutor(max_workers=6) as ex:
        runs = list(ex.map(run, jobs))
    _write(OUT / "runs.csv", runs)
    keys = list(runs[0])[3:]
    by = {(r["case"], r["policy"], r["seed"]): r for r in runs}
    summary = []
    for c in CASES:
        for p in POLICIES:
            row = {"case": c, "policy": p}
            for k in keys:
                vals = [by[c, p, s][k] for s in SEEDS if not math.isnan(by[c, p, s][k])]
                diffs = [by[c, p, s][k] - by[c, BASE, s][k] for s in SEEDS]
                diffs = [d for d in diffs if not math.isnan(d)]
                row[k], row[f"{k}_ci95"] = mean_ci(vals) if vals else (math.nan, math.nan)
                row[f"{k}_diff"], row[f"{k}_diff_ci95"] = mean_ci(diffs) if diffs else (math.nan, math.nan)
            summary.append(row)
    _write(OUT / "summary.csv", summary)
    for row in summary:
        print(f"\n== {row['case']} {row['policy']}")
        for k in keys:
            print(f"  {k:22}{row[k]:10.3f}  diff {row[f'{k}_diff']:+9.3f} ±{row[f'{k}_diff_ci95']:.3f}")


if __name__ == "__main__":
    main()
