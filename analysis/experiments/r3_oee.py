"""R3-2: OEE 손실 분석 — E10 상태 기록과 로트 기록으로 가용·성능·품질 손실을 나누고 개선 과제 순위를 정한다.

OEE 정의 (SEMI E79의 4개 효율을 가용·성능·품질 3개로 묶는다):
- 가용 (Availability)  A = 가동 가능 시간 ÷ 달력 시간 = (Productive + Standby) ÷ 전체
- 성능 (Performance)   P = 운전 효율 × 속도 효율
    운전 효율 = Productive ÷ (Productive + Standby)               → 대기(로트 없음, 배치 덜 모임) 손실
    속도 효율 = 이론 가공 시간 ÷ Productive                      → 속도 손실 (배치 덜 참, 짧은 정지, 처리 시간 변동)
    이론 가공 시간 = Σ (로트 1개의 이상 처리 시간). 이상 처리 시간 = 레시피 명목 시간
    (배치 설비는 배치 시간 ÷ 최대 로트 수, 즉 꽉 찬 배치일 때 로트 1개 몫)
- 품질 (Quality)       Q = 양품 이론 가공 시간 ÷ 이론 가공 시간
    불량 가공 = 폐기된 로트의 모든 가공 + 재작업으로 다시 한 단계의 첫 가공(식각·계측)
- OEE = A × P × Q = 양품 이론 가공 시간 ÷ 달력 시간

손실 트리 (설비 시간, h): 달력 시간 = 계획 정지(PM 종류별) + 비계획 정지(고장 원인별) + 대기 + 속도 손실(배치 덜 참,
짧은 정지·변동) + 품질 손실(재작업, 폐기) + OEE 시간.

입력은 시뮬레이션이 쓰는 CSV와 같은 형식이다 (e10_state_log, lot_log, maintenance_log, quality_log; issue #12 계약 +
quality_log). 같은 함수를 FactoryOps 실적에 쓸 수 있다.

실행 (저장소 루트에서): python analysis/experiments/r3_oee.py [--reps 5] [--cap-reps 10] [--quick]
  1부: 하루 22로트(일정 간격 투입), 품질 모델·짧은 정지 켬, 반복 5회 → OEE와 손실 트리
  2부: CONWIP 60로트(처리 능력 측정), 개선안 9개 × 반복 10회, 측정 360일 → 되찾는 생산량 순위
  한 프로세스에서 차례로 돈다 (병렬 없음). 약 5분.
결과: analysis/output/r3_oee/
"""
from __future__ import annotations

import argparse
import copy
import math
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

ANALYSIS = Path(__file__).resolve().parents[1]
if str(ANALYSIS) not in sys.path:
    sys.path.insert(0, str(ANALYSIS))

from params import load_params  # noqa: E402
from sim import (FAILURE_CAUSES, PRODUCTIVE, SCHEDULED_DOWN, STANDBY, UNSCHEDULED_DOWN, SimConfig,  # noqa: E402
                 mean_ci, simulate, write_logs)

OUT = ANALYSIS / "output" / "r3_oee"
WAFERS_PER_LOT = 25
DAYS_PER_MONTH = 365.0 / 12.0
CONWIP_LOTS = 60            # Photo 가동률이 99% 넘는 재공 (처리 능력 측정용)

LOSS_ORDER = ["PM", "고장", "대기", "속도: 배치 덜 참", "속도: 짧은 정지·변동", "품질: 재작업", "품질: 폐기", "OEE"]


# ---- OEE 계산 (CSV DataFrame 입력) ----

def ideal_minutes(params: dict) -> dict[str, float]:
    """그룹별 로트 1개의 이상 처리 시간(분). 배치 설비는 꽉 찬 배치일 때 로트 1개 몫."""
    out = {}
    for g, spec in params["groups"].items():
        k = spec["batch"]["max_lots"] if "batch" in spec else 1
        out[g] = spec["process_min"] / k
    return out


def state_hours(states: pd.DataFrame) -> pd.DataFrame:
    """e10_state_log → 설비별 상태 시간(h). 열: tool_id, group, 각 E10 상태."""
    t = states.pivot_table(index=["tool_id", "group"], columns="state", values="duration_h", aggfunc="sum",
                           fill_value=0.0)
    for s in (PRODUCTIVE, STANDBY, SCHEDULED_DOWN, UNSCHEDULED_DOWN, "Engineering", "NonScheduled"):
        if s not in t.columns:
            t[s] = 0.0
    return t.reset_index()


def classify_passes(lots: pd.DataFrame, quality: pd.DataFrame | None, params: dict) -> pd.DataFrame:
    """lot_log 한 줄(= 로트 1개의 가공 1회)마다 이상 처리 시간과 양품 여부를 붙인다.

    불량 가공: (1) 폐기된 로트의 모든 가공, (2) 같은 (lot_id, step)이 여러 번 나오면 마지막을 뺀 앞선 가공
    (재작업 때문에 다시 한 식각과 그 뒤 계측의 첫 번째).
    """
    df = lots.copy()
    ideal = ideal_minutes(params)
    df["ideal_min"] = df["group"].map(ideal)
    df = df.sort_values(["lot_id", "step", "start_time"]).reset_index(drop=True)
    n = df.groupby(["lot_id", "step"])["step"].transform("size")
    k = df.groupby(["lot_id", "step"]).cumcount()
    df["reworked"] = k < n - 1
    scrapped = set()
    if quality is not None and len(quality):
        scrapped = set(quality.loc[quality["result"] == "Scrap", "lot_id"])
    df["scrapped"] = df["lot_id"].isin(scrapped)
    df["good"] = ~(df["reworked"] | df["scrapped"])
    return df


def batch_fill_loss_h(passes: pd.DataFrame, params: dict) -> pd.Series:
    """설비별 배치 덜 참 손실(h) = Σ 배치마다 명목 배치 시간 × (1 − 로트 수 ÷ 최대 로트 수)."""
    out = {}
    b = passes[passes["batch_id"].fillna("").astype(str) != ""]
    for (tool, group), g in b.groupby(["tool_id", "group"]):
        spec = params["groups"][group]
        kmax = spec["batch"]["max_lots"]
        sizes = g.groupby("batch_id").size()
        out[tool] = float((spec["process_min"] * (1.0 - sizes / kmax)).sum()) / 60.0
    return pd.Series(out, dtype=float)


def oee_table(states: pd.DataFrame, passes: pd.DataFrame, params: dict,
              maintenance: pd.DataFrame | None = None) -> pd.DataFrame:
    """설비별 OEE와 손실 트리 (h). passes는 classify_passes 결과."""
    st = state_hours(states).set_index("tool_id")
    p = passes.copy()
    p["ideal_h"] = p["ideal_min"] / 60.0
    theo = p.groupby("tool_id")["ideal_h"].sum()
    good = p[p["good"]].groupby("tool_id")["ideal_h"].sum()
    rework = p[p["reworked"] & ~p["scrapped"]].groupby("tool_id")["ideal_h"].sum()
    scrap = p[p["scrapped"]].groupby("tool_id")["ideal_h"].sum()
    fill = batch_fill_loss_h(passes, params)

    rows = []
    for tool, r in st.iterrows():
        total = float(r[[PRODUCTIVE, STANDBY, SCHEDULED_DOWN, UNSCHEDULED_DOWN, "Engineering", "NonScheduled"]].sum())
        pr, sb = float(r[PRODUCTIVE]), float(r[STANDBY])
        th, gd = float(theo.get(tool, 0.0)), float(good.get(tool, 0.0))
        fl = float(fill.get(tool, 0.0))
        row = {
            "tool_id": tool, "group": r["group"], "total_h": total,
            "pm_h": float(r[SCHEDULED_DOWN]), "failure_h": float(r[UNSCHEDULED_DOWN]),
            "other_down_h": float(r["Engineering"] + r["NonScheduled"]),
            "standby_h": sb, "productive_h": pr, "theoretical_h": th, "good_h": gd,
            "speed_batch_h": fl, "speed_minor_var_h": pr - th - fl,
            "quality_rework_h": float(rework.get(tool, 0.0)), "quality_scrap_h": float(scrap.get(tool, 0.0)),
        }
        row["availability"] = (pr + sb) / total if total else math.nan
        row["operational_eff"] = pr / (pr + sb) if pr + sb else math.nan
        row["rate_eff"] = th / pr if pr else math.nan
        row["performance"] = th / (pr + sb) if pr + sb else math.nan
        row["quality"] = gd / th if th else math.nan
        row["oee"] = gd / total if total else math.nan
        rows.append(row)
    out = pd.DataFrame(rows)
    if maintenance is not None and len(maintenance):
        out = out.merge(_downtime_split(maintenance, out), on="tool_id", how="left").fillna(0.0)
    return out


def _downtime_split(maintenance: pd.DataFrame, oee: pd.DataFrame) -> pd.DataFrame:
    """고장 원인별·PM 종류별 시간. 기록의 비율로 E10 정지 시간(failure_h, pm_h)을 나눈다 (합이 E10과 맞게)."""
    m = maintenance.copy()
    m["key"] = np.where(m["kind"] == "Failure", "fail_" + m["cause"].fillna("Other").astype(str),
                        "pm_" + m["pm_name"].fillna("").astype(str))
    t = m.pivot_table(index="tool_id", columns="key", values="duration_h", aggfunc="sum", fill_value=0.0)
    base = oee.set_index("tool_id")
    fail_cols = [c for c in t.columns if c.startswith("fail_")]
    pm_cols = [c for c in t.columns if c.startswith("pm_")]
    for cols, target in ((fail_cols, "failure_h"), (pm_cols, "pm_h")):
        s = t[cols].sum(axis=1).replace(0, np.nan)
        t[cols] = t[cols].div(s, axis=0).mul(base[target].reindex(t.index), axis=0).fillna(0.0)
    return t.reset_index()


def group_oee(tool_oee: pd.DataFrame) -> pd.DataFrame:
    """그룹별 합계 시간으로 다시 계산한 OEE (설비 평균이 아니라 시간 가중)."""
    num = [c for c in tool_oee.columns if c.endswith("_h") or c.startswith(("fail_", "pm_"))]
    g = tool_oee.groupby("group")[num].sum()
    g["availability"] = (g["productive_h"] + g["standby_h"]) / g["total_h"]
    g["operational_eff"] = g["productive_h"] / (g["productive_h"] + g["standby_h"])
    g["rate_eff"] = g["theoretical_h"] / g["productive_h"]
    g["performance"] = g["theoretical_h"] / (g["productive_h"] + g["standby_h"])
    g["quality"] = g["good_h"] / g["theoretical_h"]
    g["oee"] = g["good_h"] / g["total_h"]
    return g.reset_index()


def loss_tree(row: pd.Series) -> dict[str, float]:
    """그룹(또는 설비) 한 줄 → 손실 트리 항목별 시간(h). 합 = 달력 시간."""
    return {
        "PM": row["pm_h"], "고장": row["failure_h"] + row.get("other_down_h", 0.0), "대기": row["standby_h"],
        "속도: 배치 덜 참": row["speed_batch_h"], "속도: 짧은 정지·변동": row["speed_minor_var_h"],
        "품질: 재작업": row["quality_rework_h"], "품질: 폐기": row["quality_scrap_h"], "OEE": row["good_h"],
    }


# ---- 시뮬레이션 실행 ----

def run_logged(params: dict, cfg: SimConfig) -> tuple[dict, dict]:
    """시뮬레이션 1회 → (요약 값, CSV에서 다시 읽은 DataFrame들). 측정 구간(warm-up 뒤)만."""
    r, fab = simulate(params, cfg)
    with tempfile.TemporaryDirectory() as d:
        write_logs(fab, d, from_h=cfg.warmup_h, until_h=cfg.warmup_h + cfg.run_h)
        dfs = {name: pd.read_csv(Path(d) / f"{name}.csv")
               for name in ("e10_state_log", "lot_log", "maintenance_log", "quality_log")}
    minor = {t.id: t.minor_stop_min / 60.0 for g in fab.groups.values() for t in g.tools}
    summary = {"throughput_per_day": r.throughput_per_day, "cycle_time_h": r.cycle_time_h,
               "lots_scrapped": r.lots_scrapped, "reworks": r.reworks, "lots_completed": r.lots_completed,
               "minor_stop_h": minor}
    del fab
    return summary, dfs


def improvement_items(params: dict) -> dict[str, tuple[dict, dict]]:
    """개선안: 이름 → (파라미터 변경, SimConfig 추가 인자). 모두 '25% 개선' 또는 '절반' 수준의 가정."""
    def scaled(group, key, f):
        p = copy.deepcopy(params)
        p["groups"][group][key] *= f
        return p

    def pm_scaled(group, name, f):
        p = copy.deepcopy(params)
        for pm in p["groups"][group]["pm"]:
            if pm["name"] == name:
                pm["duration_h"] *= f
        return p

    q = params["quality"]
    return {
        "기준": (params, {}),
        "Photo 수리 시간 −25%": (scaled("Photo", "mttr_h", 0.75), {}),
        "Photo 고장 간격 +25%": (scaled("Photo", "mtbf_h", 1.25), {}),
        "Photo 주간 PM 시간 −25%": (pm_scaled("Photo", "weekly", 0.75), {}),
        "Photo 짧은 정지 절반": (params, {"minor_stop_scale": {"Photo": 0.5}}),
        "계측 불량률 절반": (params, {"quality_overrides": {"defect_rate_per_layer": q["defect_rate_per_layer"] / 2}}),
        "재작업 가능 비율 75→90%": (params, {"quality_overrides": {"rework_share": 0.90}}),
        "Deposition 수리 시간 −25%": (scaled("Deposition", "mttr_h", 0.75), {}),
        "Etch 수리 시간 −25%": (scaled("Etch", "mttr_h", 0.75), {}),
    }


def paired(base: list[float], other: list[float]) -> tuple[float, float]:
    d = [b - a for a, b in zip(base, other)]
    return mean_ci(d)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=5, help="1부 반복 수")
    ap.add_argument("--cap-reps", type=int, default=10, help="2부 반복 수")
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    p = load_params()
    OUT.mkdir(parents=True, exist_ok=True)
    run_days = 30 if args.quick else 180
    cap_days = 30 if args.quick else 360   # 처리 능력은 Photo 고장의 우연에 크게 흔들려 더 길게 잰다
    reps = 2 if args.quick else args.reps
    cap_reps = 2 if args.quick else args.cap_reps
    t0 = time.time()

    # ---- 1부: 기준 운영(22로트/일)의 OEE와 손실 트리 ----
    tool_rows, group_rows, summaries, minor_check = [], [], [], []
    for seed in range(1, reps + 1):
        cfg = SimConfig(seed=seed, run_h=run_days * 24, quality=True, minor_stops=True, log_states=True,
                        log_lots=True, log_maintenance=True, log_quality=True)
        s, dfs = run_logged(p, cfg)
        passes = classify_passes(dfs["lot_log"], dfs["quality_log"], p)
        t = oee_table(dfs["e10_state_log"], passes, p, dfs["maintenance_log"])
        t["seed"] = seed
        tool_rows.append(t)
        g = group_oee(t)
        g["seed"] = seed
        group_rows.append(g)
        q = dfs["quality_log"]["result"].value_counts()
        summaries.append({"seed": seed, "throughput_per_day": s["throughput_per_day"], "cycle_time_h": s["cycle_time_h"],
                          "inspections": int(q.sum()), "pass": int(q.get("Pass", 0)), "rework": int(q.get("Rework", 0)),
                          "scrap": int(q.get("Scrap", 0)), "lots_completed": s["lots_completed"],
                          "lots_scrapped": s["lots_scrapped"]})
        mt = pd.Series(s["minor_stop_h"])
        for grp, gt in t.groupby("group"):
            minor_check.append({"seed": seed, "group": grp, "speed_minor_var_h": gt["speed_minor_var_h"].sum(),
                                "minor_stop_true_h": float(mt[gt["tool_id"]].sum())})
        if seed == 1:
            dfs["quality_log"].head(200).to_csv(OUT / "quality_log_sample.csv", index=False)
        del dfs, passes
    t1 = time.time()
    tools = pd.concat(tool_rows)
    groups = pd.concat(group_rows)
    ratio_cols = ["availability", "operational_eff", "rate_eff", "performance", "quality", "oee"]
    hour_cols = [c for c in groups.columns if c.endswith("_h") or c.startswith("fail_") or c.startswith("pm_")]
    g_mean = groups.groupby("group")[ratio_cols + hour_cols].mean()
    g_ci = groups.groupby("group")[ratio_cols].agg(lambda x: mean_ci(list(x))[1])
    g_out = g_mean.copy()
    for c in ratio_cols:
        g_out[c + "_ci95"] = g_ci[c]
    g_out = g_out.reset_index()
    g_out.round(4).to_csv(OUT / "oee_by_group.csv", index=False)
    tools.groupby(["tool_id", "group"])[ratio_cols + ["total_h", "productive_h", "standby_h", "pm_h",
                                                      "failure_h"]].mean().round(4).reset_index().to_csv(
        OUT / "oee_by_tool.csv", index=False)

    # 손실 트리 (그룹별, 180일 설비 시간 평균, 달력 시간 대비 비율)
    lt_rows = []
    for _, r in g_out.iterrows():
        tree = loss_tree(r)
        for k in LOSS_ORDER:
            lt_rows.append({"group": r["group"], "loss": k, "hours": tree[k], "share": tree[k] / r["total_h"]})
        for c in sorted(c for c in g_out.columns if c.startswith("fail_") or c.startswith("pm_")):
            if c.endswith("_h"):
                continue
            lt_rows.append({"group": r["group"], "loss": ("고장: " if c.startswith("fail_") else "PM: ") + c.split("_", 1)[1],
                            "hours": r[c], "share": r[c] / r["total_h"]})
    pd.DataFrame(lt_rows).round(4).to_csv(OUT / "loss_tree.csv", index=False)
    qs = pd.DataFrame(summaries)
    qs.to_csv(OUT / "quality_summary.csv", index=False)
    mc = pd.DataFrame(minor_check).groupby("group")[["speed_minor_var_h", "minor_stop_true_h"]].mean().round(2)
    mc.reset_index().to_csv(OUT / "speed_loss_check.csv", index=False)

    # ---- 2부: 처리 능력 (CONWIP)과 개선안별 되찾는 생산량 ----
    items = improvement_items(p)
    res: dict[str, list[dict]] = {}
    for name, (pv, extra) in items.items():
        res[name] = []
        for seed in range(1, cap_reps + 1):
            cfg = SimConfig(seed=seed, run_h=cap_days * 24, quality=True, minor_stops=True, conwip_lots=CONWIP_LOTS,
                            **extra)
            r, fab = simulate(pv, cfg)
            res[name].append({"th": r.throughput_per_day, "photo_avail": r.availability["Photo"],
                              "photo_util": r.utilization["Photo"], "scrap": r.lots_scrapped,
                              "ct": r.cycle_time_h})
            del fab
    t2 = time.time()
    base_th = [x["th"] for x in res["기준"]]
    rank = []
    for name, rows in res.items():
        th = [x["th"] for x in rows]
        m, h = mean_ci(th)
        d, dh = paired(base_th, th) if name != "기준" else (0.0, 0.0)
        rank.append({"item": name, "capacity_lots_per_day": m, "capacity_ci95": h,
                     "recovered_lots_per_day": d, "recovered_ci95": dh,
                     "recovered_wafers_per_month": d * WAFERS_PER_LOT * DAYS_PER_MONTH,
                     "recovered_wafers_per_month_ci95": dh * WAFERS_PER_LOT * DAYS_PER_MONTH,
                     "photo_availability": float(np.mean([x["photo_avail"] for x in rows])),
                     "photo_utilization": float(np.mean([x["photo_util"] for x in rows])),
                     "scrapped_lots": float(np.mean([x["scrap"] for x in rows]))})
    rank_df = pd.DataFrame(rank)
    rank_df = pd.concat([rank_df[rank_df["item"] == "기준"],
                         rank_df[rank_df["item"] != "기준"].sort_values("recovered_lots_per_day", ascending=False)])
    rank_df.round(4).to_csv(OUT / "improvement_ranking.csv", index=False)

    print(f"== R3-2 OEE 손실 분석: 1부 {reps}회 {t1 - t0:.0f}초, 2부 {len(items) * cap_reps}회 {t2 - t1:.0f}초 "
          f"(측정 {run_days}일·{cap_days}일, 한 프로세스) ==")
    print(g_out[["group"] + ratio_cols].round(3).to_string(index=False))
    print(qs[["inspections", "rework", "scrap", "lots_completed"]].mean().round(1).to_dict())
    print(mc.to_string())
    print(rank_df[["item", "capacity_lots_per_day", "recovered_lots_per_day", "recovered_ci95",
                   "recovered_wafers_per_month"]].round(3).to_string(index=False))
    plot(g_out, rank_df)
    print(f"결과: {OUT}")


def plot(g_out: pd.DataFrame, rank_df: pd.DataFrame) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, TEXT, TEXT_2, korean_font

    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    # 손실 항목 색: 정지(PM·고장) 계열, 대기, 속도, 품질, OEE
    colors = {"PM": "#257de0", "고장": "#9cc3f0", "대기": "#d9d9d9", "속도: 배치 덜 참": "#f2a600",
              "속도: 짧은 정지·변동": "#f8d27a", "품질: 재작업": "#ee7fac", "품질: 폐기": "#c2185b", "OEE": "#00b894"}
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8), dpi=120, gridspec_kw={"width_ratios": [1.1, 1]})
    order = ["Photo", "Deposition", "Etch", "Clean", "Metrology"]
    g = g_out.set_index("group").loc[order]
    left = np.zeros(len(order))
    for k in LOSS_ORDER:
        vals = np.array([loss_tree(g.loc[x])[k] / g.loc[x, "total_h"] for x in order]) * 100
        ax1.barh(order, vals, left=left, color=colors[k], label=k, edgecolor="white", lw=0.5)
        left += vals
    for i, x in enumerate(order):
        ax1.annotate(f"OEE {g.loc[x, 'oee']:.0%}", (100, i), xytext=(4, 0), textcoords="offset points",
                     va="center", color=TEXT, fontsize=9)
    ax1.invert_yaxis()
    ax1.set_xlim(0, 115)
    ax1.set_xlabel("달력 시간 대비 (%)")
    ax1.set_title("그룹별 손실 트리 (22로트/일)", color=TEXT, loc="left", fontsize=11)
    ax1.legend(frameon=False, fontsize=8, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.15), labelcolor=TEXT)

    r = rank_df[rank_df["item"] != "기준"].iloc[::-1]
    ax2.barh(r["item"], r["recovered_wafers_per_month"], xerr=r["recovered_wafers_per_month_ci95"],
             color="#257de0", ecolor=TEXT_2, capsize=3)
    ax2.axvline(0, color=TEXT_2, lw=1)
    ax2.set_xlabel("되찾는 생산량 (웨이퍼/월, 평균 ± 95% CI)")
    ax2.set_title("개선안별 처리 능력 증가 (CONWIP 60로트)", color=TEXT, loc="left", fontsize=11)
    for ax in (ax1, ax2):
        ax.grid(True, axis="x", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    fig.text(0.01, 0.01, "합성 파라미터와 가정 품질·짧은 정지 값 (docs/FAB_MODEL.md §4.6~4.7).", color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "oee_loss.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
