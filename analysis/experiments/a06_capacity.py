"""A06: 운영 개선 × 성능 개선 × 증설의 8개 조합을 하루 양품 27로트 목표로 판정하고 증분 NPV를 비교한다.

실행 (저장소 루트에서): python analysis/experiments/a06_capacity.py
결과: analysis/output/a06/ 의 runs.csv, grid.csv, combos.csv, cashflow.csv
판정 기준과 가정: docs/scenarios/A06_CAPACITY_INVESTMENT.md
"""
from __future__ import annotations

import csv
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

import numpy as np

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from experiments.r3_capex import ASSUMPTIONS, DAYS_PER_MONTH, LEAD_TIME_M, npv, payback_month, price  # noqa: E402
from params import load_params  # noqa: E402
from sim import Fab, SimConfig, mean_ci, summarize  # noqa: E402

OUT = ANALYSIS / "output" / "a06"
SEEDS = range(1, 11)
LOADS = range(22, 31)
WARMUP_D, RUN_D = 30, 180
TARGET_GOOD = 27.0
MAX_UTIL, MAX_QTIME, MAX_WIP_SLOPE, MAX_XFACTOR = 0.90, 0.05, 0.05, 1.6
OPS = {"dispatch_rule": "CR", "dispatch_overrides": {"Deposition": "FIFO"}, "qtime_gating": True}   # S4 권장
PHOTO_MTTR_H = 5.88                                  # 성능 개선: 현재 11.76h의 절반
NEW_TOOLS = {"Photo": 1, "Deposition": 1, "Etch": 1}
PERF_AT_M = 3                                        # 성능 개선이 효과를 내는 달 (가정). 운영 개선은 0개월
COMBOS = {("O" if o else "-") + ("P" if p else "-") + ("E" if e else "-"): (o, p, e)
          for o, p, e in product((False, True), repeat=3)}
ORDER_AT_M = {g: max(LEAD_TIME_M[x] for x in NEW_TOOLS) - LEAD_TIME_M[g] for g in NEW_TOOLS}  # 같은 달에 가동


def run(job: tuple) -> dict:
    combo, load, seed, *add = job                    # add: 증설 대수를 바꿔 볼 때만 {그룹: 대수}
    add = add[0] if add else NEW_TOOLS
    ops, perf, expand = COMBOS[combo]
    params = load_params()
    if perf:
        params["groups"]["Photo"]["mttr_h"] = PHOTO_MTTR_H
    tools = {g: params["groups"][g]["tools"] + n for g, n in add.items()} if expand else {}
    cfg = SimConfig(seed=seed, warmup_h=WARMUP_D * 24, run_h=RUN_D * 24, quality=True, lots_per_day=load,
                    tool_overrides=tools, **(OPS if ops else {}))
    fab = Fab(params, cfg)
    wip = []
    for day in range(WARMUP_D + 1, WARMUP_D + RUN_D):     # 마지막 날의 끝은 run()이 처리한다
        fab.env.run(until=day * 1440.0)
        wip.append(fab.wip)
    fab.run()
    wip.append(fab.wip)
    r = summarize(fab)
    return {"combo": combo, "load": load, "seed": seed, "good_per_day": r.throughput_per_day,
            "scrap_per_day": r.lots_scrapped / RUN_D, "wip": r.wip,
            "wip_slope": float(np.polyfit(np.arange(RUN_D), wip, 1)[0]),
            "max_util": max(u for g, u in r.utilization.items() if "batch" not in params["groups"][g]),
            "qtime_violation_rate": r.qtime_violation_rate, "x_factor": r.cycle_time_h * 60 / fab.raw_process_min,
            "on_time": r.on_time_rate}


def reasons(row: dict) -> list[str]:
    """한 투입량에서 안정 조건을 어긴 이유. 비어 있으면 통과."""
    out = []
    if row["max_util"] > MAX_UTIL:
        out.append("가동률")
    if row["qtime_violation_rate"] > MAX_QTIME:
        out.append("Q-time")
    if row["wip_slope"] > MAX_WIP_SLOPE:
        out.append("재공 증가")
    return out


def cashflows(plan: str, caps: dict, base: str = "---", demand_good: float = TARGET_GOOD, margin: float | None = None,
              case: str = "기준", delay_m: int = 0) -> list[float]:
    """기준안(무증설·무개선) 대비 월별 증분 현금흐름. 개선비는 근거가 없어 넣지 않는다."""
    a = ASSUMPTIONS
    ops, perf, expand = COMBOS[plan]
    margin = a["margin_won_per_wafer"][1] if margin is None else margin
    need = max(c["need_load"] for c in caps.values() if c["need_load"])
    if demand_good != TARGET_GOOD:
        need = math.ceil(demand_good / caps[base]["yield"])
    out = []
    for m in range(a["horizon_months"]):
        demand = min(caps[base]["cap"] + a["ramp_lots_per_month"] * m, need)
        arrived = expand and m >= max(ORDER_AT_M[g] + LEAD_TIME_M[g] for g in NEW_TOOLS) + delay_m
        now = ("O" if ops else "-") + ("P" if perf and m >= PERF_AT_M else "-") + ("E" if arrived else "-")
        good = {k: min(min(demand, caps[k]["cap"]) * caps[k]["yield"], demand_good) for k in (now, base)}
        cf = (good[now] - good[base]) * a["wafers_per_lot"] * DAYS_PER_MONTH * margin
        if expand:
            for g, n in NEW_TOOLS.items():
                cost = price(g, case) * n
                if m == ORDER_AT_M[g]:
                    cf -= cost * a["deposit_share"]
                if m == ORDER_AT_M[g] + LEAD_TIME_M[g] + delay_m:      # 지연되면 잔금과 운영비도 늦어진다
                    cf -= cost * (1 - a["deposit_share"])
                if m >= ORDER_AT_M[g] + LEAD_TIME_M[g] + delay_m:
                    cf -= cost * a["om_rate_per_year"] / 12
        out.append(cf)
    return out


def sensitivity(caps: dict, plan: str = "O-E") -> list[dict]:
    """한 번에 한 가정만 바꾼 NPV (억 원). 기준안은 무증설·무개선."""
    base_rate = ASSUMPTIONS["discount_rate"]
    cases = [("기준", {}, base_rate)]
    cases += [(f"수요 양품 {d}", {"demand_good": d}, base_rate) for d in (24, 25, 26)]
    cases += [(f"공헌이익 {m // 10000}만", {"margin": float(m)}, base_rate) for m in (750_000, 3_000_000)]
    cases += [(f"설비 가격 {c}", {"case": c}, base_rate) for c in ("낮음", "높음")]
    cases += [("가동 6개월 지연", {"delay_m": 6}, base_rate)]
    cases += [(f"할인율 {int(r * 100)}%", {}, r) for r in (0.06, 0.14)]
    out = []
    for name, kw, rate in cases:
        cf = cashflows(plan, caps, **kw)
        out.append({"case": name, "plan": plan, "npv_eok": round(npv(cf, rate) / 1e8, 1),
                    "payback_month": payback_month(cf)})
    return out


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def sizing() -> None:
    """설비를 2대만 사도 목표를 채우는지: 목표 투입량 28로트에서 세 가지 2대 조합."""
    subsets = [{"Photo": 1, "Deposition": 1}, {"Photo": 1, "Etch": 1}, {"Deposition": 1, "Etch": 1}]
    jobs = [(c, 28, s, add) for add in subsets for c in ("--E", "OPE") for s in SEEDS]
    with ProcessPoolExecutor(max_workers=6) as ex:
        runs = list(ex.map(run, jobs))
    rows = []
    for i in range(0, len(jobs), len(SEEDS)):
        sel, (combo, load, _, add) = runs[i:i + len(SEEDS)], jobs[i]
        row = {"tools": "+".join(add), "combo": combo, "load": load,
               "capex_eok": sum(price(g) * n for g, n in add.items()) / 1e8}
        for k in list(sel[0])[3:]:
            row[k], row[f"{k}_ci95"] = mean_ci([r[k] for r in sel])
        row["fail"] = "+".join(reasons(row) + ([] if row["good_per_day"] >= TARGET_GOOD else ["양품 부족"]))
        rows.append(row)
    _write(OUT / "sizing.csv", rows)
    for r in rows:
        print(r["tools"], r["combo"], f"good {r['good_per_day']:.2f} util {r['max_util']:.3f} q {r['qtime_violation_rate']:.3f} "
              f"slope {r['wip_slope']:+.2f} x {r['x_factor']:.2f} on_time {r['on_time']:.3f} fail={r['fail']}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [(c, l, s) for c in COMBOS for l in LOADS for s in SEEDS]
    with ProcessPoolExecutor(max_workers=6) as ex:
        runs = list(ex.map(run, jobs))
    _write(OUT / "runs.csv", runs)

    keys = list(runs[0])[3:]
    grid = []
    for c, l in product(COMBOS, LOADS):
        sel = [r for r in runs if r["combo"] == c and r["load"] == l]
        row = {"combo": c, "load": l}
        for k in keys:
            row[k], row[f"{k}_ci95"] = mean_ci([r[k] for r in sel])
        row["seeds_all_ok"] = sum(not reasons(r) and r["good_per_day"] >= TARGET_GOOD for r in sel)
        row["fail"] = "+".join(reasons(row))
        grid.append(row)
    _write(OUT / "grid.csv", grid)

    caps = {}
    for c in COMBOS:
        rows = [g for g in grid if g["combo"] == c]
        stable = []
        for g in rows:                       # 낮은 투입부터, 처음 어기기 직전까지
            if g["fail"]:
                break
            stable.append(g)
        last = stable[-1] if stable else None
        hit = next((g for g in stable if g["good_per_day"] >= TARGET_GOOD), None)
        nxt = rows[len(stable)] if len(stable) < len(rows) else None
        caps[c] = {"cap": last["load"] if last else 0, "row": hit or last, "need_load": hit["load"] if hit else 0,
                   "yield": last["good_per_day"] / last["load"] if last else 0.0, "next": nxt}
    if not all(v["cap"] for v in caps.values()) or not any(v["need_load"] for v in caps.values()):
        raise SystemExit(f"가정 밖의 결과: {[(c, v['cap'], v['need_load']) for c, v in caps.items()]}")

    flows = {c: cashflows(c, caps) for c in COMBOS}
    combos = []
    for c, v in caps.items():
        row, nxt = v["row"], v["next"]
        combos.append({
            "combo": c, "max_stable_load": v["cap"], "max_good_per_day": v["cap"] * v["yield"],
            "meets_target": bool(v["need_load"]), "load_for_target": v["need_load"] or "",
            "shortfall_per_day": max(0.0, TARGET_GOOD - v["cap"] * v["yield"]),
            "next_load_fail": f"{nxt['load']}: {nxt['fail']}" if nxt else "",
            "x_factor": row["x_factor"], "x_factor_ok": row["x_factor"] <= MAX_XFACTOR,
            "qtime_violation_rate": row["qtime_violation_rate"], "wip_slope": row["wip_slope"],
            "on_time": row["on_time"], "max_util": row["max_util"], "seeds_all_ok": row["seeds_all_ok"],
            "capex_eok": sum(price(g) * n for g, n in NEW_TOOLS.items()) / 1e8 if COMBOS[c][2] else 0.0,
            "npv_eok": npv(flows[c], ASSUMPTIONS["discount_rate"]) / 1e8, "payback_month": payback_month(flows[c]),
        })
    _write(OUT / "combos.csv", combos)
    _write(OUT / "cashflow.csv", [{"month": m} | {c: round(flows[c][m] / 1e8, 3) for c in COMBOS}
                                  for m in range(ASSUMPTIONS["horizon_months"])])
    for r in combos:
        print(" ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in r.items()))
    _write(OUT / "sensitivity.csv", sensitivity(caps))
    sizing()


if __name__ == "__main__":
    main()
