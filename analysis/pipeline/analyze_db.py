"""적재한 run을 SQL Server에서 SQL로 읽어 pandas로 분석하고, 시뮬레이션 CSV·API 값과 맞춰 본다.

실행 (저장소 루트에서):
    python analysis/pipeline/analyze_db.py <시뮬레이션 출력 폴더> --run-id <runId> [--no-api] [--no-sql]

세 출처:
1. truth: 시뮬레이션 CSV (e10_state_log.csv, maintenance_log.csv)를 pandas로 직접 계산
2. sql:   analysis/sql/*.sql 을 SQL Server에서 실행 (pymssql)
3. api:   FactoryOps API의 MTBF·MTTR(reliability)과 E10 상태 요약(state-summary)

환경 변수
- SQL:  FACTORYOPS_SQL_SERVER (기본 localhost), FACTORYOPS_SQL_PORT (기본 1433), FACTORYOPS_SQL_USER (기본 sa),
        FACTORYOPS_SQL_PASSWORD, FACTORYOPS_SQL_DATABASE (기본 FactoryOps)
- API:  FACTORYOPS_API, FACTORYOPS_ADMIN_USERNAME, FACTORYOPS_ADMIN_PASSWORD
결과: analysis/output/pipeline/ 의 CSV와 PNG
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.client import ApiError, Credentials, FactoryOpsClient  # noqa: E402
from pipeline.metrics import (ALL, PARETO_COLS, REL_COLS, STATE_COLS, compare, finish_state,  # noqa: E402
                              finish_reliability, load_sim_frames, summarize_agreement, to_long,
                              truth_pareto, truth_reliability, truth_state)
from pipeline.transform import E10_STATES, GROUPS, iso_z  # noqa: E402

ANALYSIS = Path(__file__).resolve().parents[1]
SQL_DIR = ANALYSIS / "sql"
OUT = ANALYSIS / "output" / "pipeline"
STATE_METRICS = STATE_COLS + ["total_h", "availability", "utilization", "utilization_uptime"]
SQL_HEADER = "DECLARE @RunId varchar(64) = %s, @From datetimeoffset = %s, @To datetimeoffset = %s;\n"


# ---- SQL ----

def sql_connect():
    import pymssql  # DB가 필요할 때만 import한다 (테스트는 DB 없이 돈다)

    pw = os.environ.get("FACTORYOPS_SQL_PASSWORD")
    if not pw:
        raise SystemExit("환경 변수 FACTORYOPS_SQL_PASSWORD를 설정하세요 (값은 출력하지 않습니다).")
    return pymssql.connect(server=os.environ.get("FACTORYOPS_SQL_SERVER", "localhost"),
                           port=os.environ.get("FACTORYOPS_SQL_PORT", "1433"),
                           user=os.environ.get("FACTORYOPS_SQL_USER", "sa"), password=pw,
                           database=os.environ.get("FACTORYOPS_SQL_DATABASE", "FactoryOps"), as_dict=True)


def run_sql(conn, name: str, run_id: str, t0: datetime, t1: datetime) -> pd.DataFrame:
    """analysis/sql/<name>.sql 을 매개변수와 함께 실행한다. 파일에는 @RunId, @From, @To만 쓴다."""
    query = SQL_HEADER + (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(query, (run_id, t0.isoformat(), t1.isoformat()))
        return pd.DataFrame(cur.fetchall())


def sql_state_frame(df: pd.DataFrame) -> pd.DataFrame:
    """e10_state_hours.sql 결과 → metrics의 state 표 모양."""
    out = pd.DataFrame({
        "group": df["EquipmentGroup"], "code": df["EquipmentCode"].fillna(ALL).map(lambda c: c if c == ALL else c.upper()),
        **{f"hours_{s}": df[f"{s}Hours"].astype(float) for s in E10_STATES},
        "total_h": df["TotalHours"].astype(float),
        "availability": df["Availability"].astype(float), "utilization": df["Utilization"].astype(float),
        "utilization_uptime": df["UtilizationOfUptime"].astype(float),
    })
    return out.set_index(["group", "code"]).sort_index()


def sql_reliability_frame(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({
        "group": df["EquipmentGroup"], "code": df["EquipmentCode"].fillna(ALL),
        "period_h": df["PeriodHours"], "failure_downtime_h": df["FailureDowntimeHours"], "pm_h": df["PmHours"],
        "operating_h": df["OperatingHours"], "failure_count": df["FailureCount"], "repair_h": df["RepairHours"],
        "mtbf_h": df["MtbfHours"], "mttr_h": df["MttrHours"],
    })
    return out.set_index(["group", "code"]).sort_index().astype(float)


def sql_pareto_frame(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({"group": df["EquipmentGroup"], "category": df["Category"],
                        "count": df["EventCount"].astype(float), "hours": df["DowntimeHours"].astype(float),
                        "share": df["Share"].astype(float), "cum_share": df["CumulativeShare"].astype(float)})
    return out.set_index(["group", "category"])


# ---- API ----

def _rel_row(r: dict) -> dict:
    return {"period_h": r["periodHours"], "failure_downtime_h": r["failureDowntimeHours"], "pm_h": r["pmHours"],
            "operating_h": r["operatingHours"], "failure_count": r["failureCount"], "repair_h": r["repairHours"],
            "mtbf_h": r["mtbfHours"], "mttr_h": r["mttrHours"]}


def api_reliability_frames(per_equipment: dict[tuple[str, str], dict], per_group: dict[str, dict]):
    """reliability 응답들 → (reliability 표, 고장 원인 파레토 표).
    per_equipment: (group, code) → GET /api/equipment/{id}/reliability 응답
    per_group:     group → GET /api/equipment/reliability?type= 응답"""
    rows = [{"group": g, "code": c, **_rel_row(r)} for (g, c), r in per_equipment.items()]
    rows += [{"group": g, "code": ALL, **_rel_row(r)} for g, r in per_group.items()]
    rel = pd.DataFrame(rows).set_index(["group", "code"]).sort_index().astype(float)
    causes = [{"group": g, "category": c["cause"], "count": c["failureCount"], "hours": c["repairHours"]}
              for g, r in per_group.items() for c in r.get("failuresByCause", [])]
    pareto = pd.DataFrame(causes, columns=["group", "category"] + PARETO_COLS).set_index(["group", "category"])
    return rel, pareto


def api_state_frame(items: list[dict]) -> pd.DataFrame:
    """GET /api/equipment/state-summary 응답의 `equipment` 항목들 → state 표.

    설비별 행의 상태 시간·가용률·가동률은 API 값 그대로다. API에는 그룹 합계가 없으므로 그룹 행은
    API의 설비별 시간을 더해 같은 공식으로 계산한다. utilization_uptime은 API가 내지 않아 뺀다."""
    rows = []
    for it in items:
        hours = it.get("hoursByState") or it.get("stateHours") or {}
        if isinstance(hours, list):   # [{state, hours}] 형태도 받는다
            hours = {h["state"]: h["hours"] for h in hours}
        row = {"group": it.get("type") or it.get("equipmentType"),
               "code": (it.get("code") or it.get("equipmentCode")).upper()}
        for s in E10_STATES:
            v = hours.get(s, hours.get(s[0].lower() + s[1:], it.get(s[0].lower() + s[1:] + "Hours", 0.0)))
            row[f"hours_{s}"] = float(v or 0.0)
        row["availability"] = it.get("availability")
        row["utilization"] = it.get("utilization")
        rows.append(row)
    per = pd.DataFrame(rows).set_index(["group", "code"]).sort_index()
    out = finish_state(per[STATE_COLS])
    eq = out.index.get_level_values("code") != ALL
    for k in ("availability", "utilization"):
        out.loc[eq, k] = per[k].astype(float).reindex(out.index[eq]).to_numpy()
    return out.drop(columns="utilization_uptime")


def fetch_api(client: FactoryOpsClient, run_id: str, codes: dict[str, str], t0: datetime, t1: datetime, log=print):
    """codes: code → group. 반환: (reliability 표, 파레토 표, state 표 또는 None)"""
    window = {"from": iso_z(t0), "to": iso_z(t1)}
    ids = {e["code"].upper(): e["id"] for e in client.get("/api/equipment")}
    per_eq = {(g, c): client.get(f"/api/equipment/{ids[c]}/reliability", **window) for c, g in codes.items()}
    groups = sorted(set(codes.values()))
    per_group = {g: client.get("/api/equipment/reliability", type=g, **window) for g in groups}
    rel, pareto = api_reliability_frames(per_eq, per_group)
    state = None
    try:
        items = []
        for g in groups:
            res = client.get("/api/equipment/state-summary", type=g, runId=run_id, **window)
            items += res.get("equipment", res.get("items", [])) if isinstance(res, dict) else res
        state = api_state_frame(items)
    except ApiError as e:
        if e.status != 404:
            raise
        log("state-summary API가 없어 (404) 상태 시간은 API와 비교하지 않는다")
    return rel, pareto, state


# ---- 보고서 ----

def e10_vs_maintenance(state: pd.DataFrame, rel: pd.DataFrame) -> pd.DataFrame:
    """같은 run의 두 기록이 서로 맞는지: E10 고장·PM 상태 시간 대 고장·PM 기록 시간 (그룹별).
    차이는 run 경계 효과다. 시뮬레이션은 측정 시작 전에 시작했거나 끝날 때 진행 중이던 고장·PM을 기록하지 않지만,
    상태 로그에는 그 구간이 들어 있다."""
    s = state.xs(ALL, level="code")
    r = rel.xs(ALL, level="code")
    out = pd.DataFrame({
        "e10_unscheduled_h": s["hours_UnscheduledDowntime"], "failure_downtime_h": r["failure_downtime_h"],
        "e10_scheduled_h": s["hours_ScheduledDowntime"], "pm_h": r["pm_h"]})
    out["failure_gap_h"] = out["e10_unscheduled_h"] - out["failure_downtime_h"]
    out["pm_gap_h"] = out["e10_scheduled_h"] - out["pm_h"]
    return out

def plot(state: pd.DataFrame, pareto: pd.DataFrame, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, TEXT, TEXT_2, korean_font

    plt.rcParams.update({"font.family": korean_font(), "axes.unicode_minus": False, "axes.edgecolor": TEXT_2,
                         "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
                         "axes.spines.top": False, "axes.spines.right": False})
    # 1) 그룹별 E10 상태 비율 (100% 가로 막대). 0인 상태는 그리지 않는다.
    colors = {"Productive": "#257de0", "Standby": "#00b894", "UnscheduledDowntime": "#f47230",
              "ScheduledDowntime": "#8e5cd9", "Engineering": "#666666", "NonScheduled": "#b0b0b0"}
    names = {"Productive": "Productive (가공)", "Standby": "Standby (대기)",
             "UnscheduledDowntime": "Unscheduled (고장)", "ScheduledDowntime": "Scheduled (PM)",
             "Engineering": "Engineering", "NonScheduled": "NonScheduled"}
    g = state.xs(ALL, level="code").reindex([x for x in GROUPS if x in state.index.get_level_values(0)])
    frac = g[[f"hours_{s}" for s in colors]].div(g["total_h"], axis=0)
    fig, ax = plt.subplots(figsize=(7.5, 3.6), dpi=120)
    left = np.zeros(len(frac))
    for s, col in colors.items():
        v = frac[f"hours_{s}"].to_numpy()
        if v.sum() <= 0:
            continue
        ax.barh(frac.index, v, left=left, color=col, height=0.6, edgecolor="white", linewidth=2, label=names[s])
        for y, (x0, w) in enumerate(zip(left, v)):
            if w >= 0.06:
                ax.text(x0 + w / 2, y, f"{w:.0%}", ha="center", va="center", color="white", fontsize=8)
        left += v
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.invert_yaxis()
    ax.set_title("그룹별 SEMI E10 상태 시간 비율 (SQL, 합성 데이터)", color=TEXT, loc="left", fontsize=11)
    ax.legend(frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.12), fontsize=8, labelcolor=TEXT)
    fig.tight_layout()
    fig.savefig(out / "e10_state_by_group.png")
    plt.close(fig)

    # 2) 정지 원인 파레토 (전체). 누적 비율은 두 번째 축 대신 막대 끝 글자로 적는다.
    p = pareto.xs("ALL", level="group").sort_values("hours", ascending=True)
    fig, ax = plt.subplots(figsize=(7.5, 3.6), dpi=120)
    bar_colors = ["#8e5cd9" if c == "PM" else "#f47230" for c in p.index]
    ax.barh(p.index, p["hours"], color=bar_colors, height=0.6)
    for y, (h, n, cum) in enumerate(zip(p["hours"], p["count"], p["cum_share"])):
        ax.text(h, y, f"  {h:,.0f}h · {int(n)}건 · 누적 {cum:.0%}", va="center", color=TEXT, fontsize=8)
    ax.set_xlim(0, p["hours"].max() * 1.45)
    ax.set_xlabel("정지 시간 합계 (시간)")
    ax.grid(True, axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.set_title("정지 원인 파레토: 고장 원인별 + PM (SQL, 합성 데이터)", color=TEXT, loc="left", fontsize=11)
    fig.tight_layout()
    fig.savefig(out / "downtime_pareto.png")
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="적재한 run을 SQL·pandas로 분석하고 세 출처를 비교")
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--no-sql", action="store_true")
    ap.add_argument("--no-api", action="store_true")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    states, maint = load_sim_frames(args.run_dir)
    t0, t1 = states["start"].min().to_pydatetime(), states["end"].max().to_pydatetime()
    print(f"run {args.run_id}: 기간 {iso_z(t0)} ~ {iso_z(t1)} ({(t1 - t0) / timedelta(days=1):.1f}일)")
    truth = {"state": truth_state(states, t0, t1), "reliability": truth_reliability(states, maint, t0, t1),
             "pareto": truth_pareto(maint, t0, t1)}
    cols = {"state": STATE_METRICS, "reliability": REL_COLS, "pareto": PARETO_COLS}
    sources: dict[str, dict[str, pd.DataFrame]] = {}

    if not args.no_sql:
        conn = sql_connect()
        try:
            sql = {"state": sql_state_frame(run_sql(conn, "e10_state_hours", args.run_id, t0, t1)),
                   "reliability": sql_reliability_frame(run_sql(conn, "reliability", args.run_id, t0, t1)),
                   "pareto": sql_pareto_frame(run_sql(conn, "downtime_pareto", args.run_id, t0, t1))}
        finally:
            conn.close()
        sources["sql"] = sql
        sql["state"].to_csv(args.out / "e10_state_hours.csv", float_format="%.4f")
        sql["reliability"].to_csv(args.out / "reliability.csv", float_format="%.4f")
        sql["pareto"].to_csv(args.out / "downtime_pareto.csv", float_format="%.4f")
        plot(sql["state"], sql["pareto"], args.out)
        cross = e10_vs_maintenance(sql["state"], sql["reliability"])
        cross.to_csv(args.out / "e10_vs_maintenance.csv", float_format="%.3f")
        print("E10 상태 시간 대 고장·PM 기록 (그룹별, SQL):")
        print(cross.round(2).to_string())

    if not args.no_api:
        client = FactoryOpsClient(Credentials.from_env())
        codes = dict(zip(states["code"], states["group"]))
        rel, pareto, state = fetch_api(client, args.run_id, codes, t0, t1)
        api = {"reliability": rel, "pareto": pareto[~pareto.index.get_level_values("category").isin(["PM"])]}
        if state is not None:
            api["state"] = state
        sources["api"] = api

    t_long = pd.concat([to_long(truth[k], k, cols[k]) for k in truth])
    others = {}
    for name, frames in sources.items():
        others[name] = pd.concat([to_long(f, k, [c for c in cols[k] if c in f.columns]) for k, f in frames.items()])
    cmp = compare(t_long, others)
    summary = summarize_agreement(cmp, list(others))
    cmp.to_csv(args.out / "agreement_detail.csv", index=False, float_format="%.6f")
    summary.to_csv(args.out / "agreement_summary.csv", index=False, float_format="%.3g")
    with pd.option_context("display.width", 200, "display.max_rows", 100):
        print(summary.to_string(index=False))
    if not args.no_sql:
        g = sources["sql"]["state"].xs(ALL, level="code")[["availability", "utilization", "utilization_uptime"]]
        r = sources["sql"]["reliability"].xs(ALL, level="code")[["failure_count", "mtbf_h", "mttr_h"]]
        print("\n그룹별 (SQL):")
        print(g.join(r).round(3).to_string())
    bad = [c for c in summary.columns if c.endswith("_agree") and (summary[c] == "NO").any()]
    print(f"\n결과: {args.out}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
