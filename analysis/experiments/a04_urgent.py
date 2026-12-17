"""A04: 긴급 5로트 + 포토 1대 고장 + 정비가 겹칠 때 대응 정책 비교.

실행 (저장소 루트에서): python analysis/experiments/a04_urgent.py
결과: analysis/output/a04/ 의 runs.csv, summary.csv

사건 (모두 가정): 예열 뒤 10일째(T)에 긴급 5로트 투입, Photo-01이 24시간 고장,
Photo-02의 주간 PM이 T+2h에 온다. quality 조건, 시드 1..30.
긴급 납기는 정책이 참조하지 않으므로 같은 실행을 18·20·24h로 각각 판정한다.
"""
from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

import numpy as np

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from params import load_params  # noqa: E402
from sim import Fab, SimConfig, mean_ci  # noqa: E402

OUT = ANALYSIS / "output" / "a04"
SEEDS = range(1, 31)
WARMUP_D, RUN_D = 30, 40
T = (WARMUP_D + 10) * 24           # 사건 시각 (h)
DOWN_H, URGENT_LOTS = 24, 5
URGENT_DUE_H = (18, 20, 24)
LONG_H = 48                        # 장기 재공 기준
EVENT = dict(urgent_lots=URGENT_LOTS, urgent_at_h=T, forced_down={"Photo-01": (T, DOWN_H)},
             pm_offsets_h={"Photo-02:weekly": (T + 2) % 168})
HOLD = dict(release_hold=(T, T + DOWN_H, 48))     # 고장 동안 정규 투입을 미루고 이후 48h에 나눠 넣는다
DEFER = dict(pm_defer={"Photo": (T, T + 48)})     # 고장 동안과 직후의 Photo PM을 48h까지 미룬다
FIRST = dict(urgent_first=True)
POLICIES = {
    "no_event": {"pm_offsets_h": EVENT["pm_offsets_h"]},       # 사건 없음 (참고)
    "fifo": EVENT,
    "urgent_first": EVENT | FIRST,
    "release_hold": EVENT | HOLD,
    "pm_defer": EVENT | DEFER,
    "combined": EVENT | FIRST | HOLD | DEFER,
    # 사후 추가 (위 결과를 보고 넣었다)
    "first_defer": EVENT | FIRST | DEFER,
    "release_hold_120h": EVENT | {"release_hold": (T, T + DOWN_H, 120)},
    "release_hold_240h": EVENT | {"release_hold": (T, T + DOWN_H, 240)},
}


def run(params: dict, seed: int, knobs: dict) -> dict:
    cfg = SimConfig(seed=seed, warmup_h=WARMUP_D * 24, run_h=RUN_D * 24, quality=True, **knobs)
    fab = Fab(params, cfg)
    hours = list(range(T - 7 * 24, T + 14 * 24))
    wip = []
    for h in hours:
        fab.env.run(until=h * 60.0)
        wip.append(fab.wip + fab.held)          # 미뤄 둔 로트도 밀린 일이다
    fab.run()

    before = float(np.mean(wip[: 7 * 24]))
    after = wip[7 * 24:]
    # 정상화: 고장이 끝난 뒤 재공이 사건 전 7일 평균 이하로 12시간 이어지는 첫 시각 (T 기준 h)
    recover = next((i for i in range(DOWN_H, len(after) - 11) if max(after[i:i + 12]) <= before), math.nan)

    due_min = fab.due_offset
    cohort = [l for l in fab.lots
              if not l.urgent and (T - 24) * 60 <= l.due - due_min < (T + 72) * 60 and not l.scrapped]
    ct = [(l.finish - (l.due - due_min)) / 60 if l.finish is not None else math.inf for l in cohort]
    urgent = [(l.finish - l.release) / 60 if l.finish is not None and not l.scrapped else math.inf
              for l in fab.lots if l.urgent]
    q = [w > lim for t, w, lim in fab.qtime_checks if T * 60 <= t < (T + 7 * 24) * 60]
    w0, w1 = T * 60, (T + 14 * 24) * 60
    left = [l for l in fab.lots if l.finish is not None and w0 <= l.finish < w1]
    done = [x for x in urgent if math.isfinite(x)]
    row = {
        "normal_lots": len(cohort),
        "normal_on_time": float(np.mean([x <= due_min / 60 for x in ct])),
        "normal_ct_h": float(np.mean([x for x in ct if math.isfinite(x)])),
        "long_wip_lots": sum(x > LONG_H for x in ct),
        "urgent_ct_h": float(np.mean(done)) if done else math.nan,
        "qtime_violation_rate": float(np.mean(q)),
        "max_wip": max(after),
        "recovery_h": recover,
        "completed_14d": sum(not l.scrapped for l in left),
        "scrapped_14d": sum(l.scrapped for l in left),
    }
    for d in URGENT_DUE_H:
        row[f"urgent_on_time_{d}h"] = sum(x <= d for x in urgent) / len(urgent) if urgent else math.nan
    return row


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    params = load_params()
    OUT.mkdir(parents=True, exist_ok=True)
    runs = [{"policy": name, "seed": s, **run(params, s, kw)} for name, kw in POLICIES.items() for s in SEEDS]
    _write(OUT / "runs.csv", runs)
    base = {r["seed"]: r for r in runs if r["policy"] == "fifo"}
    summary = []
    for name in POLICIES:
        sel = [r for r in runs if r["policy"] == name]
        row = {"policy": name, "not_recovered": sum(math.isnan(r["recovery_h"]) for r in sel)}
        for k in list(sel[0])[2:]:
            pairs = [(r[k], base[r["seed"]][k]) for r in sel]
            vals = [a for a, _ in pairs if not math.isnan(a)]
            diffs = [a - b for a, b in pairs if not math.isnan(a - b)]
            row[k], row[f"{k}_ci95"] = mean_ci(vals) if vals else (math.nan, math.nan)
            row[f"{k}_diff"], row[f"{k}_diff_ci95"] = mean_ci(diffs) if diffs else (math.nan, math.nan)
        summary.append(row)
    _write(OUT / "summary.csv", summary)
    keys = [k for k in runs[0] if k not in ("policy", "seed")]
    for row in summary:
        print(f"\n== {row['policy']}  (미회복 {row['not_recovered']}/{len(SEEDS)})")
        for k in keys:
            print(f"  {k:22}{row[k]:9.3f}   vs fifo {row[f'{k}_diff']:+8.3f} ±{row[f'{k}_diff_ci95']:.3f}")


if __name__ == "__main__":
    main()
