"""시나리오 3: 고장과 PM이 재공에 주는 영향, PM 일정 개선안.

입력은 시뮬레이션이 쓰는 e10_state_log.csv와 maintenance_log.csv (계약은 issue #12). FactoryOps의 상태·고장·PM
기록과 같은 모양이라 같은 함수를 실적 데이터에도 쓸 수 있다.

1. SEMI E10 상태별 시간, 가용률, 가동률 (그룹·설비별)
2. MTBF·MTTR (기록에서 다시 계산해 입력값과 비교)
3. 정지 시간 파레토 (고장 원인별, PM 종류별)
4. PM 일정 대안: 기준(설비별로 주기 안에서 고르게) / 엇갈림 없음(같은 시각) / 겹침을 줄이도록 고른 시각
   → 같은 시드로 짝지어 WIP·사이클 타임 비교

실행 (저장소 루트에서): python analysis/experiments/s3_pm.py [--reps 10] [--workers 6] [--quick]
결과: analysis/output/s3/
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

from params import load_params  # noqa: E402

OUT = ANALYSIS / "output" / "s3"

E10 = ["Productive", "Standby", "Engineering", "ScheduledDowntime", "UnscheduledDowntime", "NonScheduled"]


# ---- 1. E10 상태 시간 ----

def load_log(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path, keep_default_na=False)
    for c in ("start_time", "end_time"):
        df[c] = pd.to_datetime(df[c])
    return df


def clip_hours(df: pd.DataFrame, t0: pd.Timestamp, t1: pd.Timestamp) -> pd.Series:
    """각 구간이 [t0, t1]과 겹치는 시간(h)."""
    s = df["start_time"].clip(lower=t0, upper=t1)
    e = df["end_time"].clip(lower=t0, upper=t1)
    return (e - s).dt.total_seconds() / 3600.0


def e10_table(states: pd.DataFrame, t0: pd.Timestamp, t1: pd.Timestamp, by: str = "group") -> pd.DataFrame:
    """그룹(또는 설비)별 E10 상태 시간(h)과 비율, 가용률, 가동률.

    가용률 = (Productive + Standby) ÷ 전체 시간 (설비가 쓸 수 있는 상태인 비율, docs/FAB_MODEL.md 5장과 같은 정의)
    가동률 = Productive ÷ (Productive + Standby) (쓸 수 있는 시간 가운데 실제로 가공한 비율, 손계산 가동률과 같은 정의)
    """
    d = states.assign(hours=clip_hours(states, t0, t1))
    t = d.pivot_table(index=by, columns="state", values="hours", aggfunc="sum", fill_value=0.0)
    for s in E10:
        if s not in t:
            t[s] = 0.0
    t = t[E10]
    total = t.sum(axis=1)
    out = t.copy()
    for s in E10:
        out[f"{s}_frac"] = t[s] / total
    up = t["Productive"] + t["Standby"]
    out["availability"] = up / total
    out["utilization"] = t["Productive"] / up
    out["total_h"] = total
    return out


# ---- 2. MTBF·MTTR ----

def mtbf_mttr(maint: pd.DataFrame, states: pd.DataFrame, t0: pd.Timestamp, t1: pd.Timestamp,
              by: str = "group") -> pd.DataFrame:
    """그룹별 고장 횟수, MTTR(평균 수리 시간), MTBF(가동 가능 시간 ÷ 고장 횟수).

    시뮬레이션은 고장 간격을 '가동 중(가공 + 대기) 시간' 기준으로 뽑으므로, MTBF도 Productive + Standby 시간으로 나눈다.
    고장은 시작 시각이 측정 구간 안인 것만 센다.
    """
    f = maint[(maint["kind"] == "Failure") & (maint["start_time"] >= t0) & (maint["start_time"] < t1)]
    up = e10_table(states, t0, t1, by)
    up_h = up["Productive"] + up["Standby"]
    g = f.groupby(by)["duration_h"].agg(["count", "mean"]).rename(columns={"count": "failures", "mean": "mttr_h"})
    g = g.reindex(up.index).fillna({"failures": 0})
    g["up_h"] = up_h
    g["mtbf_h"] = g["up_h"] / g["failures"].where(g["failures"] > 0)
    return g


# ---- 3. 정지 시간 파레토 ----

def downtime_pareto(maint: pd.DataFrame, t0: pd.Timestamp, t1: pd.Timestamp, group: str | None = None) -> pd.DataFrame:
    """정지 원인별 시간(h) 내림차순과 누적 비율. 고장은 원인(cause), PM은 'PM-주기 이름'으로 묶는다."""
    d = maint if group is None else maint[maint["group"] == group]
    d = d.assign(hours=clip_hours(d, t0, t1))
    d = d[d["hours"] > 0]
    cat = np.where(d["kind"] == "Failure", "고장: " + d["cause"].astype(str), "PM: " + d["pm_name"].astype(str))
    t = d.assign(category=cat).groupby(["category"]).agg(hours=("hours", "sum"), events=("hours", "size"))
    t["kind"] = [("Failure" if c.startswith("고장") else "PreventiveMaintenance") for c in t.index]
    t = t.sort_values("hours", ascending=False)
    t["share"] = t["hours"] / t["hours"].sum()
    t["cum_share"] = t["share"].cumsum()
    return t.reset_index()


# ---- 4. PM 일정 ----

def pm_first_times(params: dict, group: str, stagger: bool = True, offsets_h: dict | None = None,
                   n_tools: int | None = None) -> dict[tuple[str, str], float]:
    """(설비, PM 이름) → 첫 PM 시각(h). sim.py의 규칙과 같다:
    엇갈림이면 주기 × (i + 0.5) / 대수, 아니면 주기의 절반. offsets_h에 "설비:PM" 또는 "설비" 키가 있으면 그 값.
    """
    spec = params["groups"][group]
    n = spec["tools"] if n_tools is None else n_tools
    offsets_h = offsets_h or {}
    out = {}
    for i in range(n):
        tool = f"{group}-{i + 1:02d}"
        for pm in spec.get("pm", []):
            iv = pm["interval_h"]
            first = iv * (i + 0.5) / n if stagger else iv * 0.5
            off = offsets_h.get(f"{tool}:{pm['name']}", offsets_h.get(tool))
            out[(tool, pm["name"])] = float(off) if off is not None else first
    return out


def pm_intervals(params: dict, group: str, first: dict[tuple[str, str], float], horizon_h: float) -> list[tuple[str, float, float]]:
    """계획상 PM 구간 (설비, 시작 h, 끝 h).

    sim.py처럼 한 설비의 PM은 하나씩 한다: 앞 PM이 끝나지 않았으면 다음 PM은 그 끝에 시작한다 (다음 주기는 계획
    시각 기준이라 밀림이 쌓이지 않는다). 진행 중 로트를 마치느라 늦어지는 시간(최대 처리 시간 1회)과 고장은 무시한다.
    """
    spec = params["groups"][group]
    dur = {pm["name"]: (pm["interval_h"], pm["duration_h"]) for pm in spec.get("pm", [])}
    planned: dict[str, list[tuple[float, float]]] = {}
    for (tool, name), t in first.items():
        iv, d = dur[name]
        while t < horizon_h:
            planned.setdefault(tool, []).append((t, d))
            t += iv
    out = []
    for tool, items in planned.items():
        free = -math.inf
        for t, d in sorted(items):
            s = max(t, free)
            out.append((tool, s, s + d))
            free = s + d
    return out


def concurrency(intervals: list[tuple[str, float, float]], t0: float, t1: float) -> dict[int, float]:
    """[t0, t1]에서 PM 중인 설비 수가 k인 시간(h). 같은 설비의 PM끼리 겹치면 한 대로 센다."""
    by_tool: dict[str, list[tuple[float, float]]] = {}
    for tool, s, e in intervals:
        by_tool.setdefault(tool, []).append((max(s, t0), min(e, t1)))
    events = []
    for spans in by_tool.values():
        # 같은 설비의 겹치는 구간을 합친다
        spans = sorted((s, e) for s, e in spans if e > s)
        merged: list[list[float]] = []
        for s, e in spans:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        for s, e in merged:
            events += [(s, 1), (e, -1)]
    events.sort(key=lambda x: (x[0], x[1]))
    out: dict[int, float] = {}
    k, last = 0, t0
    for t, delta in events:
        out[k] = out.get(k, 0.0) + (t - last)
        k += delta
        last = t
    out[k] = out.get(k, 0.0) + (t1 - last)
    return {kk: v for kk, v in out.items() if v > 1e-12}


def overlap_hours(intervals, t0: float, t1: float, at_least: int = 2) -> float:
    return sum(v for k, v in concurrency(intervals, t0, t1).items() if k >= at_least)


def optimize_offsets(params: dict, group: str, t0: float, t1: float, step_h: float = 6.0, rounds: int = 3,
                     start: dict[tuple[str, str], float] | None = None) -> dict[tuple[str, str], float]:
    """좌표 하강: (설비, PM)마다 첫 PM 시각을 주기 안에서 step_h 간격으로 바꿔 보며
    '2대 이상 동시에 PM 중인 시간'이 가장 짧은 값을 고른다. 같으면 지금 값(기준)을 유지한다."""
    spec = params["groups"][group]
    iv = {pm["name"]: pm["interval_h"] for pm in spec.get("pm", [])}
    cur = dict(start or pm_first_times(params, group))

    def cost(first):
        return overlap_hours(pm_intervals(params, group, first, t1), t0, t1)

    best = cost(cur)
    for _ in range(rounds):
        improved = False
        for key in sorted(cur):
            name = key[1]
            for cand in np.arange(0.0, iv[name], step_h):
                trial = dict(cur)
                trial[key] = float(cand)
                c = cost(trial)
                if c < best - 1e-9:
                    best, cur, improved = c, trial, True
        if not improved:
            break
    return cur


def offsets_for_sim(first: dict[tuple[str, str], float]) -> dict[str, float]:
    """SimConfig.pm_offsets_h 형식 ("설비:PM" → h)."""
    return {f"{tool}:{name}": round(t, 3) for (tool, name), t in first.items()}


# ---- 실험 ----

def _run_logged(job: dict) -> dict:
    """시뮬레이션 1회를 상태·고장/PM 기록과 함께 돌리고, 기록을 CSV로 쓴 뒤 다시 읽어 표를 만든다 (실적 데이터와 같은 경로)."""
    from sim import SimConfig, simulate, write_maintenance_log, write_state_log

    p = job["params"]
    cfg = SimConfig(seed=job["seed"], warmup_h=job["warmup_h"], run_h=job["run_h"], log_states=True,
                    log_maintenance=True, lots_per_day=job.get("lots_per_day"))
    r, fab = simulate(p, cfg)
    raw = Path(job["raw_dir"])
    raw.mkdir(parents=True, exist_ok=True)
    sp, mp = raw / f"e10_state_log_seed{job['seed']}.csv", raw / f"maintenance_log_seed{job['seed']}.csv"
    write_state_log(fab, sp)
    write_maintenance_log(fab, mp)
    states, maint = load_log(sp), load_log(mp)
    t0 = cfg.start_time + pd.Timedelta(hours=cfg.warmup_h)
    t1 = t0 + pd.Timedelta(hours=cfg.run_h)
    return {"seed": job["seed"], "e10": e10_table(states, t0, t1), "mtbf": mtbf_mttr(maint, states, t0, t1),
            "pareto": downtime_pareto(maint, t0, t1), "pareto_photo": downtime_pareto(maint, t0, t1, "Photo"),
            "wip": r.wip, "cycle_time_h": r.cycle_time_h}


def _run_schedule(job: dict) -> dict:
    from sim import SimConfig, simulate

    cfg = SimConfig(seed=job["seed"], warmup_h=job["warmup_h"], run_h=job["run_h"], lots_per_day=job["lots_per_day"],
                    pm_stagger=job["pm_stagger"], pm_offsets_h=job["pm_offsets_h"])
    r, _ = simulate(job["params"], cfg)
    return {k: job[k] for k in ("schedule", "lots_per_day", "seed")} | {
        "cycle_time_h": r.cycle_time_h, "wip": r.wip, "throughput_per_day": r.throughput_per_day,
        "qtime_violation_rate": r.qtime_violations / max(1, r.qtime_checks),
        **{f"wait_h_{g}": w for g, w in r.mean_wait_h_by_group.items()},
        **{f"avail_{g}": a for g, a in r.availability.items()}}


def _pool(fn, jobs, workers):
    if workers <= 1:
        return [fn(j) for j in jobs]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, jobs, chunksize=1))


def _mean_ci(values) -> tuple[float, float]:
    from sim import mean_ci

    return mean_ci([float(v) for v in values])


MAINT_ALTERNATIVES = {  # 이름 → (바꿀 키, 배수, PM 이름 또는 None)
    "Photo 수리 시간 −25%": ("mttr_h", 0.75, None),
    "Photo 주간 PM 시간 −25%": ("duration_h", 0.75, "weekly"),
}


def improve(params: dict, group: str, key: str, factor: float, pm_name: str | None = None) -> dict:
    """정비 개선안: 그룹의 MTTR 또는 특정 PM 소요 시간에 배수를 곱한 사본."""
    import copy

    p = copy.deepcopy(params)
    spec = p["groups"][group]
    if pm_name is None:
        spec[key] = spec[key] * factor
    else:
        for pm in spec["pm"]:
            if pm["name"] == pm_name:
                pm[key] = pm[key] * factor
    return p


def schedules(params: dict, t0: float, t1: float) -> dict[str, dict]:
    """PM 일정 대안: 이름 → {"pm_stagger", "pm_offsets_h", 그룹별 계획상 겹침 시간}."""
    pm_groups = [g for g, s in params["groups"].items() if s.get("pm")]
    opt = {g: optimize_offsets(params, g, t0, t1) for g in pm_groups}
    out = {
        "기준 (주기 안에서 고르게)": {"pm_stagger": True, "pm_offsets_h": {}, "first": {g: pm_first_times(params, g) for g in pm_groups}},
        "엇갈림 없음": {"pm_stagger": False, "pm_offsets_h": {},
                    "first": {g: pm_first_times(params, g, stagger=False) for g in pm_groups}},
        "Photo 겹침 최소화": {"pm_stagger": True, "pm_offsets_h": offsets_for_sim(opt["Photo"]),
                         "first": {g: (opt[g] if g == "Photo" else pm_first_times(params, g)) for g in pm_groups}},
        "전 그룹 겹침 최소화": {"pm_stagger": True, "pm_offsets_h": {k: v for g in pm_groups for k, v in offsets_for_sim(opt[g]).items()},
                          "first": opt},
    }
    for sc in out.values():
        sc["overlap_h"] = {g: overlap_hours(pm_intervals(params, g, sc["first"][g], t1), t0, t1) for g in pm_groups}
        sc["max_concurrent"] = {g: max(concurrency(pm_intervals(params, g, sc["first"][g], t1), t0, t1)) for g in pm_groups}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    p = load_params()
    reps = 2 if args.quick else args.reps
    warmup_h, run_h = 30 * 24, (30 if args.quick else 180) * 24
    t0h, t1h = warmup_h, warmup_h + run_h
    OUT.mkdir(parents=True, exist_ok=True)
    groups = list(p["groups"])
    t_start = time.time()

    # ---- 1~3. 기록 분석 (기준 22로트/일) ----
    raw = ANALYSIS / "output" / "raw" / "s3"
    jobs = [{"params": p, "seed": 1 + i, "warmup_h": warmup_h, "run_h": run_h, "raw_dir": str(raw)} for i in range(reps)]
    logged = _pool(_run_logged, jobs, args.workers)
    t_logged = time.time() - t_start

    e10 = pd.concat([r["e10"].assign(seed=r["seed"]) for r in logged])
    e10_rows = []
    for g in groups:
        d = e10.loc[g]
        row = {"group": g}
        for c in [f"{s}_frac" for s in E10] + ["availability", "utilization"]:
            row[c], row[f"{c}_ci95"] = _mean_ci(d[c])
        e10_rows.append(row)
    e10_df = pd.DataFrame(e10_rows)
    e10_df.round(4).to_csv(OUT / "e10_by_group.csv", index=False)

    from params import availability

    mt = pd.concat([r["mtbf"].assign(seed=r["seed"]) for r in logged])
    mt_rows = []
    for g in groups:
        d = mt.loc[g]
        spec = p["groups"][g]
        row = {"group": g, "failures_per_tool_run": float(d["failures"].mean()) / spec["tools"]}
        row["mtbf_h"], row["mtbf_ci95"] = _mean_ci(d["mtbf_h"])
        row["mttr_h"], row["mttr_ci95"] = _mean_ci(d["mttr_h"])
        row["mtbf_input_h"], row["mttr_input_h"] = spec["mtbf_h"], spec["mttr_h"]
        row["availability_sim"] = float(e10_df.set_index("group").loc[g, "availability"])
        row["availability_hand"] = availability(spec)
        mt_rows.append(row)
    mt_df = pd.DataFrame(mt_rows)
    mt_df.round(4).to_csv(OUT / "mtbf_mttr.csv", index=False)

    def pareto_sum(key):
        d = pd.concat([r[key] for r in logged]).groupby(["category", "kind"], as_index=False)[["hours", "events"]].sum()
        d[["hours", "events"]] = d[["hours", "events"]] / reps          # 반복 1회(180일) 평균
        d = d.sort_values("hours", ascending=False).reset_index(drop=True)
        d["share"] = d["hours"] / d["hours"].sum()
        d["cum_share"] = d["share"].cumsum()
        return d

    par_all, par_photo = pareto_sum("pareto"), pareto_sum("pareto_photo")
    par_all.round(4).to_csv(OUT / "downtime_pareto_all.csv", index=False)
    par_photo.round(4).to_csv(OUT / "downtime_pareto_photo.csv", index=False)
    # 샘플 기록 (warm-up 직후 7일, 시드 1)
    lo = pd.Timestamp("2026-01-01") + pd.Timedelta(hours=warmup_h)
    m1 = load_log(raw / "maintenance_log_seed1.csv")
    m1[(m1["start_time"] >= lo) & (m1["start_time"] < lo + pd.Timedelta(days=7))].to_csv(
        OUT / "maintenance_log_sample.csv", index=False, date_format="%Y-%m-%dT%H:%M:%S")

    print(f"== 시나리오 3: 기록 분석 {reps}회 ({t_logged:.0f}초) ==")
    print(e10_df[["group", "Productive_frac", "Standby_frac", "ScheduledDowntime_frac", "UnscheduledDowntime_frac",
                  "availability", "utilization"]].round(3).to_string(index=False))
    print(mt_df[["group", "mtbf_h", "mtbf_ci95", "mttr_h", "mttr_ci95", "mtbf_input_h", "mttr_input_h",
                 "availability_sim", "availability_hand"]].round(3).to_string(index=False))
    print("  정지 시간 파레토 (전체, 반복 1회 평균 h):")
    print(par_all.round(3).head(10).to_string(index=False))

    # ---- 4. PM 일정 대안 ----
    sc = schedules(p, t0h, t1h)
    sched_rows = []
    for name, s in sc.items():
        for g, ov in s["overlap_h"].items():
            sched_rows.append({"schedule": name, "group": g, "overlap_2plus_h": ov, "max_concurrent": s["max_concurrent"][g]})
    pd.DataFrame(sched_rows).round(3).to_csv(OUT / "pm_schedule_overlap.csv", index=False)
    pd.DataFrame([{"key": k, "first_pm_h": v} for k, v in sc["전 그룹 겹침 최소화"]["pm_offsets_h"].items()]).to_csv(
        OUT / "pm_offsets_chosen.csv", index=False)
    print("  계획상 2대 이상 동시 PM 시간 (측정 180일, h):")
    print(pd.DataFrame(sched_rows).pivot(index="schedule", columns="group", values="overlap_2plus_h").round(1).to_string())

    loads = [22, 23]
    # 일정 대안 + 비교용 정비 개선안 (같은 정지 시간을 줄이는 다른 방법)
    alts = {name: (p, v["pm_stagger"], v["pm_offsets_h"]) for name, v in sc.items()}
    for name, (key, factor, pm_name) in MAINT_ALTERNATIVES.items():
        alts[name] = (improve(p, "Photo", key, factor, pm_name), True, {})
    sjobs = [{"params": pp, "seed": 1 + i, "warmup_h": warmup_h, "run_h": run_h, "lots_per_day": s_, "schedule": name,
              "pm_stagger": st, "pm_offsets_h": off}
             for s_ in loads for name, (pp, st, off) in alts.items() for i in range(reps)]
    t1 = time.time()
    sres = _pool(_run_schedule, sjobs, args.workers)
    print(f"  PM 일정 시뮬레이션 {len(sjobs)}회, {time.time() - t1:.0f}초")
    by = {(r["lots_per_day"], r["schedule"], r["seed"]): r for r in sres}
    base_name = "기준 (주기 안에서 고르게)"
    eff = []
    for s_ in loads:
        for name in alts:
            row = {"lots_per_day": s_, "schedule": name}
            for m in ["cycle_time_h", "wip", "qtime_violation_rate", "wait_h_Photo", "wait_h_Deposition"]:
                vals = [by[(s_, name, 1 + i)][m] for i in range(reps)]
                row[m], row[f"{m}_ci95"] = _mean_ci(vals)
                d = [by[(s_, base_name, 1 + i)][m] - by[(s_, name, 1 + i)][m] for i in range(reps)]
                row[f"{m}_reduction"], row[f"{m}_reduction_ci95"] = _mean_ci(d) if name != base_name else (0.0, 0.0)
            eff.append(row)
    eff_df = pd.DataFrame(eff)
    eff_df.round(4).to_csv(OUT / "pm_schedule_effect.csv", index=False)
    for _, r in eff_df.iterrows():
        print(f"    {r['lots_per_day']}로트 {r['schedule']:<16} CT {r['cycle_time_h']:.2f} ± {r['cycle_time_h_ci95']:.2f}h"
              f" (감소 {r['cycle_time_h_reduction']:.2f} ± {r['cycle_time_h_reduction_ci95']:.2f}), "
              f"WIP {r['wip']:.2f} (감소 {r['wip_reduction']:.2f} ± {r['wip_reduction_ci95']:.2f}), "
              f"Q-time {r['qtime_violation_rate']:.1%}")
    plot(e10_df, par_all, par_photo, eff_df, sc, p, t0h, t1h)
    print(f"총 {time.time() - t_start:.0f}초. 결과: {OUT}")


def plot(e10_df, par_all, par_photo, eff_df, sc, params, t0h, t1h) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, TEXT, TEXT_2, korean_font

    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    state_colors = {"Productive": "#257de0", "Standby": "#c8c8c8", "ScheduledDowntime": "#00b894",
                    "UnscheduledDowntime": "#f47230"}
    labels = {"Productive": "가공", "Standby": "대기(로트 없음)", "ScheduledDowntime": "계획 정지(PM)",
              "UnscheduledDowntime": "비계획 정지(고장)"}

    # 그림 1: E10 상태 비율과 정지 파레토
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.8), dpi=120)
    y = np.arange(len(e10_df))[::-1]
    left = np.zeros(len(e10_df))
    for s, c in state_colors.items():
        v = e10_df[f"{s}_frac"].to_numpy() * 100
        ax1.barh(y, v, left=left, color=c, edgecolor="white", linewidth=1, height=0.6, label=labels[s])
        left += v
    for yi, (_, r) in zip(y, e10_df.iterrows()):
        ax1.annotate(f"가용률 {r['availability']:.1%}", (100, yi), xytext=(4, 0), textcoords="offset points",
                     va="center", fontsize=8, color=TEXT)
    ax1.set_yticks(y)
    ax1.set_yticklabels(e10_df["group"])
    ax1.set_xlim(0, 125)
    ax1.set_xlabel("달력 시간 대비 비율 (%)")
    ax1.set_title("SEMI E10 상태 시간 (22로트/일, 반복 평균)", color=TEXT, loc="left", fontsize=11)
    ax1.legend(frameon=False, labelcolor=TEXT, fontsize=8, ncol=2, loc="lower right", bbox_to_anchor=(1.0, -0.32))

    d = par_photo
    x = np.arange(len(d))
    colors = ["#f47230" if k == "Failure" else "#00b894" for k in d["kind"]]
    ax2.bar(x, d["hours"], color=colors, edgecolor="white", linewidth=1)
    for xi, (_, r) in zip(x, d.iterrows()):
        ax2.annotate(f"{r['hours']:.0f}h\n누적 {r['cum_share']:.0%}", (xi, r["hours"]), xytext=(0, 3),
                     textcoords="offset points", ha="center", fontsize=7, color=TEXT)
    ax2.set_xticks(x)
    ax2.set_xticklabels(d["category"], rotation=35, ha="right", fontsize=8)
    ax2.set_ylabel("정지 시간 (h, Photo 4대 합, 180일)")
    ax2.set_title("Photo 정지 원인 파레토 (주황: 고장, 초록: PM)", color=TEXT, loc="left", fontsize=11)
    for ax in (ax1, ax2):
        ax.grid(True, axis="x" if ax is ax1 else "y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    fig.text(0.01, 0.01, "합성 데이터 (docs/FAB_MODEL.md). e10_state_log.csv, maintenance_log.csv에서 계산.",
             color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "e10_pareto.png")
    plt.close(fig)

    # 그림 2: Photo PM 일정 (계획상 동시 PM 대수)과 일정별 사이클 타임
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.8), dpi=120, gridspec_kw={"width_ratios": [3, 2]})
    win0, win1 = t0h, t0h + 28 * 24
    for i, name in enumerate(["기준 (주기 안에서 고르게)", "Photo 겹침 최소화"]):
        iv = pm_intervals(params, "Photo", sc[name]["first"]["Photo"], win1)
        for tool, s, e in iv:
            if e <= win0 or s >= win1:
                continue
            k = int(tool[-2:]) - 1
            yv = i * 5.5 + (3 - k)
            ax1.barh(yv, (min(e, win1) - max(s, win0)) / 24, left=(max(s, win0) - win0) / 24, height=0.7,
                     color="#00b894", edgecolor="white")
    ax1.set_yticks([i * 5.5 + (3 - k) for i in range(2) for k in range(4)])
    ax1.set_yticklabels([f"{n[:6]} · Photo-0{k + 1}" for n in ["기준", "겹침 최소화"] for k in range(4)], fontsize=8)
    ax1.set_xlabel("warm-up 뒤 경과 일")
    ax1.set_title("Photo PM 계획 (처음 28일)", color=TEXT, loc="left", fontsize=11)
    ax1.grid(True, axis="x", color=GRID, lw=0.8)
    ax1.set_axisbelow(True)

    series = ["#257de0", "#f47230"]
    for j, s_ in enumerate(sorted(eff_df["lots_per_day"].unique())):
        d = eff_df[eff_df["lots_per_day"] == s_]
        yy = np.arange(len(d))[::-1] + (0.18 if j == 0 else -0.18)
        ax2.barh(yy, d["cycle_time_h"], xerr=d["cycle_time_h_ci95"], height=0.34, color=series[j], capsize=2,
                 edgecolor="white", label=f"{s_}로트/일")
        for yv, v in zip(yy, d["cycle_time_h"]):
            ax2.annotate(f"{v:.1f}", (v, yv), xytext=(14, 0), textcoords="offset points", va="center", fontsize=8,
                         color=TEXT)
    names = list(dict.fromkeys(eff_df["schedule"]))
    ax2.set_yticks(np.arange(len(names))[::-1])
    ax2.set_yticklabels(names, fontsize=8)
    ax2.set_xlabel("사이클 타임 (h, 평균 ± 95% CI)")
    ax2.set_title("PM 일정·정비 개선안별 사이클 타임", color=TEXT, loc="left", fontsize=11)
    ax2.legend(frameon=False, labelcolor=TEXT, fontsize=8, loc="lower right")
    ax2.grid(True, axis="x", color=GRID, lw=0.8)
    ax2.set_axisbelow(True)
    fig.text(0.01, 0.01, "합성 데이터. 왼쪽은 계획상 PM 구간(로트 마무리 지연·고장 제외). 오른쪽은 같은 시드 10회 반복.",
             color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "pm_schedule.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
