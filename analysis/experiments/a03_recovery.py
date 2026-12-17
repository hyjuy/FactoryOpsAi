"""A03: 고장 1건을 대기·진단·부품 대기·수리·검증 구간으로 나누고, 복구 시간 단축 효과를 계산한다.

실행 (저장소 루트에서): python analysis/experiments/a03_recovery.py
결과: analysis/output/a03/ 의 phases_sample.csv, phase_summary.csv, reconcile.csv, mttr_effect.csv

- 구간 비율은 recovery_assumptions.yaml의 가정이다. 비율 결과는 관측이 아니라 입력이 되돌아온 것이다
- 총 시간은 바꾸지 않는다. 난수는 별도 열이라 시뮬레이션 결과에 영향이 없다
- 시뮬레이션이 끝날 때 진행 중인 고장은 정비 기록에 없어 나누지 않는다 (reconcile.csv의 차이)
"""
from __future__ import annotations

import copy
import csv
import sys
from pathlib import Path

import numpy as np
import yaml

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from params import load_params  # noqa: E402
from sim import FAILURE, UNSCHEDULED_DOWN, SimConfig, _iso, mean_ci, simulate  # noqa: E402

OUT = ANALYSIS / "output" / "a03"
SEEDS = range(1, 11)
PHASES = ("waiting", "diagnosis", "part_wait", "repair", "verification")
REDUCTIONS = (0.0, 0.1, 0.2, 0.3)      # Photo MTTR 단축률


def assumptions() -> dict:
    return yaml.safe_load((ANALYSIS / "recovery_assumptions.yaml").read_text(encoding="utf-8"))


def split(start: float, end: float, spec: dict, rng) -> list[tuple[str, float, float]]:
    """[start, end)를 이어지는 구간으로 나눈다. 길이 0인 구간은 빼고, 마지막 경계는 end 그대로."""
    w = dict(spec["weights"])
    if rng.random() >= spec["part_wait_prob"]:
        w["part_wait"] = 0.0
    names = [p for p in PHASES if w[p] > 0]
    edges = start + (end - start) * np.cumsum([0.0] + [w[p] for p in names]) / sum(w[p] for p in names)
    edges[-1] = end
    return [(p, float(a), float(b)) for p, a, b in zip(names, edges, edges[1:])]


def check(start: float, end: float, phases: list) -> None:
    """겹침·누락·합계 검사. 틀리면 ValueError."""
    if not phases or phases[0][1] != start or phases[-1][2] != end:
        raise ValueError("처음이나 끝이 고장 구간과 다르다")
    for (_, a, b), nxt in zip(phases, phases[1:] + [None]):
        if b <= a:
            raise ValueError("길이가 0 이하인 구간")
        if nxt and nxt[1] != b:
            raise ValueError("구간이 겹치거나 비어 있다")


def decompose(fab, seed: int, spec: dict) -> list[dict]:
    rng = np.random.default_rng([seed, 15485863])
    rows = []
    records = sorted((r for r in fab.maintenance_log if r[2] == FAILURE), key=lambda r: (r[5], r[0]))
    for i, (tool, group, _, cause, _, t0, t1) in enumerate(records, 1):
        phases = split(t0, t1, spec, rng)
        check(t0, t1, phases)
        rows += [{"failure_id": f"F{seed:02d}-{i:04d}", "equipment_code": tool.upper(), "group": group,
                  "cause": cause, "phase": p, "start_min": a, "end_min": b} for p, a, b in phases]
    return rows


def started_after(rows: list[dict], t: float) -> list[dict]:
    """고장 시작이 t 이후인 고장의 구간 전부. 경계에 걸친 고장을 조각내지 않는다."""
    first: dict[str, float] = {}
    for r in rows:
        first.setdefault(r["failure_id"], r["start_min"])
    return [r for r in rows if first[r["failure_id"]] >= t]


def _overlap_h(a: float, b: float, lo: float, hi: float) -> float:
    return max(0.0, min(b, hi) - max(a, lo)) / 60.0


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    params, spec = load_params(), assumptions()
    OUT.mkdir(parents=True, exist_ok=True)
    groups = list(params["groups"])
    per_seed, reconcile, sample = [], [], []
    for seed in SEEDS:
        cfg = SimConfig(seed=seed, quality=True, log_maintenance=True)
        res, fab = simulate(params, cfg)
        rows = decompose(fab, seed, spec)
        measured = started_after(rows, cfg.warmup_min)
        if seed == 1:
            cut = [r for r in measured if r["group"] == "Photo"]
            ids = sorted({r["failure_id"] for r in cut})[:5]
            sample = [{**{k: r[k] for k in ("failure_id", "equipment_code", "cause", "phase")},
                       "started_at": _iso(fab, r["start_min"]) + "Z", "ended_at": _iso(fab, r["end_min"]) + "Z",
                       "duration_h": round((r["end_min"] - r["start_min"]) / 60, 6), "assumed": True}
                      for r in cut if r["failure_id"] in ids]
        for g in groups:
            sel = [r for r in measured if r["group"] == g]
            n = len({r["failure_id"] for r in sel})
            hours = {p: sum((r["end_min"] - r["start_min"]) / 60 for r in sel if r["phase"] == p) for p in PHASES}
            total = sum(hours.values())
            per_seed.append({"seed": seed, "group": g, "failures": n, "mttr_h": total / n,
                             **{f"share_{p}": hours[p] / total for p in PHASES}})
            # 독립 대조: E10 비계획 정지 시간(시뮬레이터 누적)과 나눈 구간의 합 (측정 구간으로 자름)
            tools = params["groups"][g]["tools"]
            e10 = res.state_fraction[g][UNSCHEDULED_DOWN] * tools * cfg.run_h
            split_h = sum(_overlap_h(r["start_min"], r["end_min"], cfg.warmup_min, cfg.end_min)
                          for r in rows if r["group"] == g)
            reconcile.append({"seed": seed, "group": g, "e10_unscheduled_h": round(e10, 6),
                              "phase_sum_h": round(split_h, 6), "unrecorded_h": round(e10 - split_h, 6)})
    _write(OUT / "phases_sample.csv", sample)
    summary = []
    for g in groups:
        sel = [s for s in per_seed if s["group"] == g]
        row = {"group": g}
        for k in ("failures", "mttr_h", *(f"share_{p}" for p in PHASES)):
            row[k], row[f"{k}_ci95"] = mean_ci([s[k] for s in sel])
        summary.append(row)
    _write(OUT / "phase_summary.csv", summary)
    _write(OUT / "reconcile.csv", reconcile)

    effect, base = [], None
    for cut in REDUCTIONS:
        p = copy.deepcopy(params)
        p["groups"]["Photo"]["mttr_h"] *= 1 - cut
        runs = [simulate(p, SimConfig(seed=s, quality=True))[0] for s in SEEDS]
        vals = {"cycle_time_h": [r.cycle_time_h for r in runs], "wip": [r.wip for r in runs],
                "on_time_rate": [r.on_time_rate for r in runs],
                "completed_per_day": [r.throughput_per_day for r in runs]}
        base = base or vals
        row = {"mttr_reduction": cut, "photo_mttr_h": round(p["groups"]["Photo"]["mttr_h"], 4)}
        for k, v in vals.items():
            row[k] = mean_ci(v)[0]
            row[f"{k}_diff"], row[f"{k}_diff_ci95"] = mean_ci([x - y for x, y in zip(v, base[k])])
        effect.append(row)
    _write(OUT / "mttr_effect.csv", effect)

    for row in summary:
        print(row["group"], {k: round(v, 3) for k, v in row.items() if k != "group" and not k.endswith("ci95")})
    bad = max(abs(r["unrecorded_h"]) for r in reconcile)
    print("E10 대조: 차이 있는 행", sum(abs(r["unrecorded_h"]) > 1e-4 for r in reconcile), "/", len(reconcile),
          "최대", round(bad, 3), "h,", "최소", min(r["unrecorded_h"] for r in reconcile))
    for row in effect:
        print({k: round(v, 3) for k, v in row.items()})


if __name__ == "__main__":
    main()
