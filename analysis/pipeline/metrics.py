"""세 출처(시뮬레이션 CSV, SQL, API)의 지표를 같은 모양의 표로 맞추고 비교한다.

표 세 개 (모두 pandas DataFrame):
- state: 인덱스 (group, code). code가 "*"이면 그룹 합계 행.
  열: hours_<E10 상태>, total_h, availability, utilization, utilization_uptime
    SEMI E10 (FactoryOps state-summary API와 같은 정의): 운영 시간 = 전체 − NonScheduled,
      availability = (Productive + Standby + Engineering) / 운영 시간, utilization = Productive / 운영 시간
    utilization_uptime = Productive / (Productive + Standby): analysis/sim.py RunResult의 "가동률"
- reliability: 인덱스 (group, code). 열: period_h, failure_downtime_h, pm_h, operating_h,
  failure_count, repair_h, mtbf_h, mttr_h  (README의 MTBF·MTTR 정의와 같다)
- pareto: 인덱스 (group, category). group "ALL"은 전체. category는 고장 원인 또는 "PM".
  열: count (기간 안에 시작한 건수), hours (그 기록들의 전체 길이)

시뮬레이션 CSV로 계산한 값을 정답(truth)으로 둔다.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.transform import E10_STATES, MAINT_LOG, STATE_LOG, equipment_code, parse_time

ALL = "*"
STATE_COLS = [f"hours_{s}" for s in E10_STATES]
REL_COLS = ["period_h", "failure_downtime_h", "pm_h", "operating_h", "failure_count", "repair_h", "mtbf_h", "mttr_h"]
PARETO_COLS = ["count", "hours"]


def _hours(delta) -> np.ndarray | float:
    return pd.to_timedelta(delta) / pd.Timedelta(hours=1)


def _times(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series.map(lambda s: parse_time(s).isoformat()), utc=True)


def load_sim_frames(run_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    s = pd.read_csv(Path(run_dir) / STATE_LOG, dtype=str)
    s["code"] = s["tool_id"].map(equipment_code)
    s["start"], s["end"] = _times(s["start_time"]), _times(s["end_time"])
    mpath = Path(run_dir) / MAINT_LOG
    if mpath.exists():
        m = pd.read_csv(mpath, dtype=str, keep_default_na=False)
    else:
        m = pd.DataFrame(columns=["tool_id", "group", "kind", "cause", "pm_name", "start_time", "end_time"])
    m["code"] = m["tool_id"].map(equipment_code)
    m["start"], m["end"] = _times(m["start_time"]), _times(m["end_time"])
    return s, m


# ---- 상태 시간 ----

def finish_state(per_eq: pd.DataFrame) -> pd.DataFrame:
    """설비별 상태 시간(hours_* 열, 인덱스 group, code)에 그룹 합계 행과 비율을 붙인다."""
    per_eq = per_eq.reindex(columns=STATE_COLS, fill_value=0.0).fillna(0.0)
    grp = per_eq.groupby(level="group").sum()
    grp.index = pd.MultiIndex.from_arrays([grp.index, [ALL] * len(grp)], names=["group", "code"])
    out = pd.concat([per_eq, grp]).sort_index()
    out["total_h"] = out[STATE_COLS].sum(axis=1)
    ops = (out["total_h"] - out["hours_NonScheduled"]).replace(0, np.nan)
    out["availability"] = (out["hours_Productive"] + out["hours_Standby"] + out["hours_Engineering"]) / ops
    out["utilization"] = out["hours_Productive"] / ops
    up = out["hours_Productive"] + out["hours_Standby"]
    out["utilization_uptime"] = out["hours_Productive"] / up.replace(0, np.nan)
    return out


def truth_state(states: pd.DataFrame, t0: datetime, t1: datetime) -> pd.DataFrame:
    a = states["start"].clip(lower=pd.Timestamp(t0))
    b = states["end"].clip(upper=pd.Timestamp(t1))
    h = _hours(b - a).clip(lower=0)
    df = states.assign(h=h)
    per = df.pivot_table(index=["group", "code"], columns="state", values="h", aggfunc="sum", fill_value=0.0)
    per.columns = [f"hours_{c}" for c in per.columns]
    return finish_state(per)


# ---- MTBF·MTTR ----

def finish_reliability(per_eq: pd.DataFrame) -> pd.DataFrame:
    """설비별 period_h, failure_downtime_h, pm_h, failure_count, repair_h → 그룹 합계와 MTBF·MTTR.
    그룹 값은 설비 값을 더한 뒤 나눈다 (API와 같은 방식)."""
    base = per_eq[["period_h", "failure_downtime_h", "pm_h", "failure_count", "repair_h"]].astype(float)
    grp = base.groupby(level="group").sum()
    grp.index = pd.MultiIndex.from_arrays([grp.index, [ALL] * len(grp)], names=["group", "code"])
    out = pd.concat([base, grp]).sort_index()
    out["operating_h"] = out["period_h"] - out["failure_downtime_h"] - out["pm_h"]
    n = out["failure_count"].replace(0, np.nan)
    out["mtbf_h"] = out["operating_h"] / n
    out["mttr_h"] = out["repair_h"] / n
    return out[REL_COLS]


def truth_reliability(states: pd.DataFrame, maint: pd.DataFrame, t0: datetime, t1: datetime) -> pd.DataFrame:
    t0, t1 = pd.Timestamp(t0), pd.Timestamp(t1)
    eq = states[["group", "code"]].drop_duplicates().set_index(["group", "code"]).sort_index()
    m = maint[(maint["start"] < t1) & (maint["end"] > t0)].copy()
    m["clip_h"] = _hours(m["end"].clip(upper=t1) - m["start"].clip(lower=t0))
    m["full_h"] = _hours(m["end"] - m["start"])
    fail = m["kind"] == "Failure"
    counted = fail & (m["start"] >= t0)
    rows = []
    for g, c in eq.index:
        mm = m["code"] == c
        rows.append({
            "group": g, "code": c, "period_h": _hours(t1 - t0),
            "failure_downtime_h": m.loc[mm & fail, "clip_h"].sum(),
            "pm_h": m.loc[mm & (m["kind"] == "PreventiveMaintenance"), "clip_h"].sum(),
            "failure_count": int((mm & counted).sum()),
            "repair_h": m.loc[mm & counted, "full_h"].sum(),
        })
    return finish_reliability(pd.DataFrame(rows).set_index(["group", "code"]))


# ---- 파레토 ----

def finish_pareto(per_group: pd.DataFrame) -> pd.DataFrame:
    """인덱스 (group, category), 열 count, hours → 전체(ALL) 행과 누적 비율을 붙인다."""
    per_group = per_group[PARETO_COLS].astype(float)
    tot = per_group.groupby(level="category").sum()
    tot.index = pd.MultiIndex.from_arrays([["ALL"] * len(tot), tot.index], names=["group", "category"])
    out = pd.concat([per_group, tot])
    out = out.reset_index().sort_values(["group", "hours", "category"], ascending=[True, False, True])
    out["share"] = out["hours"] / out.groupby("group")["hours"].transform("sum")
    out["cum_share"] = out.groupby("group")["share"].cumsum()
    return out.set_index(["group", "category"])


def truth_pareto(maint: pd.DataFrame, t0: datetime, t1: datetime) -> pd.DataFrame:
    t0, t1 = pd.Timestamp(t0), pd.Timestamp(t1)
    m = maint[(maint["start"] >= t0) & (maint["start"] < t1)].copy()
    m["category"] = np.where(m["kind"] == "Failure", m["cause"], "PM")
    m["hours"] = _hours(m["end"] - m["start"])
    per = m.groupby(["group", "category"]).agg(count=("hours", "size"), hours=("hours", "sum"))
    return finish_pareto(per)


# ---- 비교 ----

def to_long(df: pd.DataFrame, table: str, cols: list[str]) -> pd.DataFrame:
    keys = list(df.index.names)
    long = df[cols].reset_index().melt(id_vars=keys, var_name="metric", value_name="value")
    long = long.rename(columns={keys[1]: "key"})
    long.insert(0, "table", table)
    return long


def as_source(long: pd.DataFrame, name: str) -> pd.DataFrame:
    """이 출처가 낸 행이라는 표시(<name>_has). 값이 NaN(null)이어도 낸 것이다."""
    return long.assign(**{f"{name}_has": True})


def compare(truth: pd.DataFrame, others: dict[str, pd.DataFrame], rel_tol: float = 1e-6,
            abs_tol: float = 1e-6) -> pd.DataFrame:
    """long 형식 표들을 (table, group, key, metric)으로 합쳐 출처별 차이와 일치 여부를 붙인다.

    `<출처>_agree`: 값이 있는 행만 True/False, 그 출처가 내지 않는 지표는 NaN(비교 안 함).
    정답이 NaN인 행(고장 0건의 MTBF 등)은 출처 값도 NaN이면 일치로 본다.
    """
    keys = ["table", "group", "key", "metric"]
    out = truth.rename(columns={"value": "truth"})
    for name, df in others.items():
        out = out.merge(as_source(df, name).rename(columns={"value": name}), on=keys, how="outer")
    for name in others:
        t, v = out["truth"].astype(float), out[name].astype(float)
        diff = (v - t).abs()
        tol = np.maximum(abs_tol, rel_tol * t.abs())
        agree = pd.Series(np.where(v.notna(), diff <= tol, np.nan), index=out.index, dtype=object)
        agree[t.isna() & v.isna() & out[f"{name}_has"].fillna(False).astype(bool)] = True
        out[f"{name}_diff"] = diff
        out[f"{name}_agree"] = agree
        out = out.drop(columns=f"{name}_has")
    return out.sort_values(keys).reset_index(drop=True)


def summarize_agreement(cmp: pd.DataFrame, sources: list[str]) -> pd.DataFrame:
    """(table, metric)마다 비교한 행 수, 최대 차이, 모두 일치했는지."""
    rows = []
    for (table, metric), g in cmp.groupby(["table", "metric"], sort=False):
        row = {"table": table, "metric": metric, "rows": len(g)}
        for s in sources:
            a = g[f"{s}_agree"].dropna()
            row[f"{s}_compared"] = len(a)
            row[f"{s}_max_abs_diff"] = float(g[f"{s}_diff"].max()) if len(a) else np.nan
            row[f"{s}_agree"] = ("yes" if a.all() else "NO") if len(a) else "-"
        rows.append(row)
    return pd.DataFrame(rows)
