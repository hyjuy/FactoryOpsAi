"""R3-1: 시나리오 1 증설안에 돈을 붙인다 — 투자비(CAPEX), 감가상각, 웨이퍼당 원가, 증산량, 회수 기간, NPV.

새 시뮬레이션은 돌리지 않는다. 시나리오 1의 시뮬레이션 결과(analysis/output/s1/capacity_sim_grid.csv,
투입량 22~27로트 × 증설 조합 5개 × 10회 반복)를 그대로 읽고, 아래 ASSUMPTIONS의 금액 가정을 곱한다.

계산 순서:
1. 증설 조합마다 "지킬 수 있는 최대 투입량"을 시나리오 1의 기준으로 정한다.
   - 필수: 기준 1(손계산 가동률 90% 이하, Clean 제외) + 기준 3(Q-time 위반 5% 이하)
   - 참고: 기준 2(X-factor 1.6 이하)까지 지키는 투입량도 함께 적는다
2. 조합별 투자비, 연간 감가상각·운영비, 웨이퍼당 원가(구간 설비 전체 기준)
3. 발주 계획(어떤 설비를 몇 개월 뒤에 발주하나)별로 60개월 월별 현금흐름:
   증산 웨이퍼 × 웨이퍼당 공헌이익 − 새 설비 운영비 − 투자비 지급(발주 때 계약금, 가동 때 잔금)
   → NPV(할인율 연 10%), 단순 회수 기간, ROI, 손익분기 공헌이익
4. "증설하지 않으면" 잃는 웨이퍼와 금액, 사이클 타임

실행 (저장소 루트에서): python analysis/experiments/r3_capex.py   (1초 안쪽, 시뮬레이션 없음)
결과: analysis/output/r3_capex/
"""
from __future__ import annotations

import csv
import math
import sys
from dataclasses import dataclass
from pathlib import Path

ANALYSIS = Path(__file__).resolve().parents[1]
if str(ANALYSIS) not in sys.path:
    sys.path.insert(0, str(ANALYSIS))

from experiments.s1_capacity_sim import CONFIGS, hand_utilization, variant  # noqa: E402
from params import load_params  # noqa: E402

GRID_CSV = ANALYSIS / "output" / "s1" / "capacity_sim_grid.csv"
OUT = ANALYSIS / "output" / "r3_capex"

EOK = 1e8                       # 1억 원
DAYS_PER_MONTH = 365.0 / 12.0

# ---- 금액 가정 (모두 가정. docs/scenarios/R3_CAPEX_ROI.md 2장에 근거) ----
# 대당 가격 (억 원): (낮음, 기준, 높음). Photo·Deposition·Etch는 시나리오 1(S1_CAPACITY.md 4장)의 범위와 같고
# 기준값은 그 가운데 값이다. Clean·Metrology는 증설 대상이 아니라 기존 설비 원가 계산에만 쓴다.
TOOL_PRICE_EOK = {
    "Photo": (300.0, 650.0, 1000.0),
    "Deposition": (50.0, 100.0, 150.0),
    "Etch": (50.0, 100.0, 150.0),
    "Clean": (30.0, 50.0, 80.0),
    "Metrology": (30.0, 50.0, 80.0),
}
LEAD_TIME_M = {"Photo": 12, "Deposition": 6, "Etch": 6}   # 발주 → 가동 (개월), S1_CAPACITY.md 4장
ASSUMPTIONS = {
    "deposit_share": 0.30,          # 발주 때 계약금 비율. 잔금은 가동(설치·검증 완료) 때
    "om_rate_per_year": 0.08,       # 연간 운영비(서비스 계약·부품·유틸리티) ÷ 설비 가격
    "life_years": 5,                # 감가상각 내용연수 (정액법, 잔존가치 0)
    "discount_rate": 0.10,          # 연 할인율 (자본비용)
    "horizon_months": 60,           # 평가 기간 = 내용연수
    "margin_won_per_wafer": (75e4, 150e4, 300e4),   # 웨이퍼 1장 증산의 공헌이익 (낮음, 기준, 높음)
    "wafers_per_lot": 25,
    "base_starts": 22,              # 지금 투입 (로트/일)
    "target_starts": 27,            # 증산 목표
    "ramp_lots_per_month": 1,       # 수요가 매달 하루 1로트씩 는다 (S1 가정)
    "max_util": 0.90,               # 기준 1
    "max_qtime_violation": 0.05,    # 기준 3
    "max_xfactor": 1.6,             # 기준 2 (참고)
}
PRICE_CASES = {"낮음": 0, "기준": 1, "높음": 2}

# 발주 계획: 이름 → {그룹: 발주 월(결정 시점 = 0)}
PLANS: dict[str, dict[str, int]] = {
    "A 증설 안 함": {},
    "B Photo만": {"Photo": 0},
    "C Photo+Dep (Dep 6개월 뒤 발주)": {"Photo": 0, "Deposition": 6},
    "D Photo+Dep+Etch (Dep·Etch 6개월 뒤 발주)": {"Photo": 0, "Deposition": 6, "Etch": 6},
    "E Photo+Dep+Etch (모두 지금 발주)": {"Photo": 0, "Deposition": 0, "Etch": 0},
    "F Photo+Dep+Etch (6개월 기다린 뒤 발주)": {"Photo": 6, "Deposition": 12, "Etch": 12},
}
BASELINE_PLAN = "A 증설 안 함"


# ---- 시나리오 1 결과 읽기와 최대 투입량 ----

def load_grid(path: Path = GRID_CSV) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            if k not in ("config", "hand_util_max_group"):
                r[k] = float(v)
        r["starts"] = int(r["starts"])
    return rows


def config_name(add: dict[str, int]) -> str | None:
    """그룹별 추가 대수 → 시나리오 1 조합 이름. 없으면 None."""
    norm = {g: n for g, n in add.items() if n}
    for name, a in CONFIGS.items():
        if a == norm:
            return name
    return None


def feasible(row: dict, hand_util: dict[str, float], params: dict, a: dict = ASSUMPTIONS,
             with_xfactor: bool = False) -> bool:
    """시나리오 1의 증설 기준을 지키는가. 기준 1(Clean 제외) + 기준 3, 선택으로 기준 2."""
    ok_util = all(u <= a["max_util"] for g, u in hand_util.items() if "batch" not in params["groups"][g])
    ok_q = row["qtime_violation_rate"] <= a["max_qtime_violation"]
    ok_x = row["x_factor"] <= a["max_xfactor"] if with_xfactor else True
    return ok_util and ok_q and ok_x


def max_starts_table(grid: list[dict], params: dict, a: dict = ASSUMPTIONS) -> dict[str, dict]:
    """조합별 최대 투입량. 투입량을 22부터 올려 가며 처음 기준을 어기기 직전 값 (시뮬레이션하지 않은 불안정 조합은 어김)."""
    by = {(r["starts"], r["config"]): r for r in grid}
    starts = sorted({r["starts"] for r in grid})
    out = {}
    for name, add in CONFIGS.items():
        res = {"config": name}
        for key, wx in (("max_starts", False), ("max_starts_xfactor", True)):
            best = None
            for s in starts:
                row = by.get((s, name))
                if row is None or not feasible(row, hand_utilization(variant(params, s, add)), params, a, wx):
                    break
                best = s
            res[key] = best
        res["tested_up_to"] = max((s for s in starts if (s, name) in by), default=None)
        out[name] = res
    return out


def cap_for(arrived: dict[str, int], caps: dict[str, dict]) -> int:
    """가동 중인 추가 설비 조합으로 지킬 수 있는 최대 투입량. 시나리오 1에 없는 조합(예: Photo 없이 Dep만)은
    그 조합에 포함되는 시뮬레이션 조합 중 가장 큰 값을 쓴다 (Photo가 막으면 Dep를 더해도 늘지 않는다고 본다)."""
    best = caps["현재"]["max_starts"]
    for name, add in CONFIGS.items():
        if all(arrived.get(g, 0) >= n for g, n in add.items()):
            best = max(best, caps[name]["max_starts"])
    return best


# ---- 금액 계산 ----

def price(group: str, case: str = "기준") -> float:
    """대당 가격 (원)."""
    return TOOL_PRICE_EOK[group][PRICE_CASES[case]] * EOK


def npv(cashflows: list[float], annual_rate: float) -> float:
    """월별 현금흐름(0개월 = 결정 시점)의 현재가치 합. 월 할인율 = (1 + 연 할인율)^(1/12) − 1."""
    mr = (1.0 + annual_rate) ** (1.0 / 12.0) - 1.0
    return sum(cf / (1.0 + mr) ** m for m, cf in enumerate(cashflows))


def payback_month(cashflows: list[float]) -> int | None:
    """누적 현금흐름이 0 이상이 되어 이후 다시 음수로 떨어지지 않는 첫 달. 없으면 None. 투자가 없으면 0."""
    cum, first = 0.0, None
    for m, cf in enumerate(cashflows):
        cum += cf
        if cum >= 0:
            if first is None:
                first = m
        else:
            first = None
    return first


def fleet_cost_per_wafer(params: dict, add: dict[str, int], starts: float, case: str = "기준",
                         a: dict = ASSUMPTIONS) -> dict:
    """구간 설비 전체(기존 + 추가)의 웨이퍼당 연간 원가 = (감가상각 + 운영비) ÷ 연간 웨이퍼."""
    value = sum(price(g, case) * (spec["tools"] + add.get(g, 0)) for g, spec in params["groups"].items())
    dep = value / a["life_years"]
    om = value * a["om_rate_per_year"]
    wafers = starts * a["wafers_per_lot"] * 365.0
    return {"fleet_value_eok": value / EOK, "depreciation_eok_per_year": dep / EOK, "om_eok_per_year": om / EOK,
            "wafers_per_year": wafers, "cost_per_wafer_won": (dep + om) / wafers,
            "depreciation_per_wafer_won": dep / wafers}


@dataclass
class PlanResult:
    name: str
    orders: dict[str, int]
    capex_won: float
    starts: list[int]               # 월별 실제 투입 (로트/일)
    demand: list[int]
    cashflows: list[float]          # 기준안(증설 안 함) 대비 증분 현금흐름 (원)
    extra_wafers: list[float]       # 기준안 대비 월별 증산 웨이퍼
    npv_won: float
    payback_m: int | None
    lost_wafers: float              # 수요를 못 채운 웨이퍼 (60개월 합)

    @property
    def roi(self) -> float:
        """단순 ROI = (평가 기간 증분 현금흐름 합) ÷ 투자비. 투자비 자체는 현금흐름에서 이미 뺐다."""
        return sum(self.cashflows) / self.capex_won if self.capex_won else math.nan


def demand_path(a: dict = ASSUMPTIONS) -> list[int]:
    return [min(a["base_starts"] + a["ramp_lots_per_month"] * m, a["target_starts"])
            for m in range(a["horizon_months"])]


def simulate_plan(name: str, orders: dict[str, int], caps: dict[str, dict], margin: float, case: str = "기준",
                  a: dict = ASSUMPTIONS) -> PlanResult:
    """발주 계획의 월별 투입량과 기준안 대비 증분 현금흐름."""
    H = a["horizon_months"]
    dem = demand_path(a)
    base_cap = caps["현재"]["max_starts"]
    wpm = a["wafers_per_lot"] * DAYS_PER_MONTH          # 하루 1로트 = 월 웨이퍼
    starts, cfs, extra = [], [], []
    capex = sum(price(g, case) for g in orders)
    for m in range(H):
        arrived = {g: 1 for g, om in orders.items() if m >= om + LEAD_TIME_M[g]}
        s = min(dem[m], cap_for(arrived, caps))
        s0 = min(dem[m], base_cap)
        cf = (s - s0) * wpm * margin
        cf -= sum(price(g, case) * a["om_rate_per_year"] / 12.0 for g in arrived)
        for g, om in orders.items():                     # 계약금과 잔금
            if m == om:
                cf -= price(g, case) * a["deposit_share"]
            if m == om + LEAD_TIME_M[g]:
                cf -= price(g, case) * (1.0 - a["deposit_share"])
        starts.append(s)
        extra.append((s - s0) * wpm)
        cfs.append(cf)
    lost = sum((d - s) * wpm for d, s in zip(dem, starts))
    return PlanResult(name, orders, capex, starts, dem, cfs, extra, npv(cfs, a["discount_rate"]),
                      payback_month(cfs), lost)


def breakeven_margin(orders: dict[str, int], caps: dict[str, dict], case: str = "기준",
                     a: dict = ASSUMPTIONS) -> float:
    """NPV = 0이 되는 웨이퍼당 공헌이익 (원). NPV는 공헌이익에 대해 1차식이라 두 점으로 푼다."""
    n0 = simulate_plan("", orders, caps, 0.0, case, a).npv_won
    n1 = simulate_plan("", orders, caps, 1e6, case, a).npv_won
    if n1 == n0:
        return math.inf
    return -n0 / (n1 - n0) * 1e6


# ---- 실행 ----

def write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 4) if isinstance(v, float) and math.isfinite(v) else v) for k, v in r.items()})


def main() -> None:
    p = load_params()
    a = ASSUMPTIONS
    grid = load_grid()
    by = {(r["starts"], r["config"]): r for r in grid}
    caps = max_starts_table(grid, p, a)
    base_margin = a["margin_won_per_wafer"][1]
    wpm = a["wafers_per_lot"] * DAYS_PER_MONTH
    OUT.mkdir(parents=True, exist_ok=True)

    # 1. 증설 조합별 표
    base_s = caps["현재"]["max_starts"]
    opt_rows = []
    for name, add in CONFIGS.items():
        c = caps[name]
        s = c["max_starts"]
        row = by[(s, name)]
        capex = sum(price(g) * n for g, n in add.items())
        fc = fleet_cost_per_wafer(p, add, s)
        inc_w = (s - base_s) * wpm
        inc_om = capex * a["om_rate_per_year"] / 12.0
        monthly = inc_w * base_margin - inc_om
        opt_rows.append({
            "config": name, "added_tools": sum(add.values()),
            "capex_low_eok": sum(price(g, "낮음") * n for g, n in add.items()) / EOK,
            "capex_base_eok": capex / EOK,
            "capex_high_eok": sum(price(g, "높음") * n for g, n in add.items()) / EOK,
            "max_starts": s, "max_starts_xfactor": c["max_starts_xfactor"], "tested_up_to": c["tested_up_to"],
            "throughput_per_day": row["throughput_per_day"], "cycle_time_h": row["cycle_time_h"],
            "qtime_violation_rate": row["qtime_violation_rate"],
            "wafers_per_month": s * wpm, "incremental_wafers_per_month": inc_w,
            "added_depreciation_eok_per_year": capex / a["life_years"] / EOK,
            "fleet_cost_per_wafer_won": fc["cost_per_wafer_won"],
            "incremental_cost_per_incremental_wafer_won":
                (capex / a["life_years"] + capex * a["om_rate_per_year"]) / (inc_w * 12) if inc_w else math.nan,
            "steady_monthly_cashflow_eok": monthly / EOK,
            "simple_payback_months_after_install": capex / monthly if monthly > 0 else math.nan,
        })
    write_csv(OUT / "capex_options.csv", opt_rows)

    # 2. 발주 계획별 현금흐름
    plans = {n: simulate_plan(n, o, caps, base_margin) for n, o in PLANS.items()}
    plan_rows, monthly_rows = [], []
    for n, r in plans.items():
        plan_rows.append({
            "plan": n, "orders": " ".join(f"{g}@{m}" for g, m in r.orders.items()) or "-",
            "capex_eok": r.capex_won / EOK, "npv_eok": r.npv_won / EOK,
            "payback_month": r.payback_m if r.payback_m is not None else "",
            "roi_5y": r.roi, "extra_wafers_5y": sum(r.extra_wafers), "lost_wafers_5y": r.lost_wafers,
            "starts_month12": r.starts[12], "breakeven_margin_won": breakeven_margin(r.orders, caps) if r.orders else "",
        })
        cum = 0.0
        for m in range(a["horizon_months"]):
            cum += r.cashflows[m]
            monthly_rows.append({"plan": n, "month": m, "demand": r.demand[m], "starts": r.starts[m],
                                 "extra_wafers": r.extra_wafers[m], "cashflow_eok": r.cashflows[m] / EOK,
                                 "cumulative_eok": cum / EOK})
    write_csv(OUT / "capex_plans.csv", plan_rows)
    write_csv(OUT / "capex_monthly.csv", monthly_rows)

    # 3. 민감도: 가격 × 공헌이익 → 계획 C, D의 NPV
    sens = []
    for plan in ("C Photo+Dep (Dep 6개월 뒤 발주)", "D Photo+Dep+Etch (Dep·Etch 6개월 뒤 발주)"):
        for case in PRICE_CASES:
            for mg in a["margin_won_per_wafer"]:
                r = simulate_plan(plan, PLANS[plan], caps, mg, case)
                sens.append({"plan": plan, "price_case": case, "margin_won": mg, "npv_eok": r.npv_won / EOK,
                             "payback_month": r.payback_m if r.payback_m is not None else "",
                             "breakeven_margin_won": breakeven_margin(PLANS[plan], caps, case)})
    # 할인율 민감도 (기준 가격·기준 공헌이익)
    for rate in (0.06, 0.10, 0.14):
        aa = dict(a, discount_rate=rate)
        r = simulate_plan("D", PLANS["D Photo+Dep+Etch (Dep·Etch 6개월 뒤 발주)"], caps, base_margin, "기준", aa)
        sens.append({"plan": f"D (할인율 {rate:.0%})", "price_case": "기준", "margin_won": base_margin,
                     "npv_eok": r.npv_won / EOK, "payback_month": r.payback_m if r.payback_m is not None else "",
                     "breakeven_margin_won": breakeven_margin(r.orders, caps, "기준", aa)})
    # 수요 목표 민감도: 수요가 24·25로트에서 멈추면
    for target in (24, 25, 27):
        aa = dict(a, target_starts=target)
        for plan in ("B Photo만", "C Photo+Dep (Dep 6개월 뒤 발주)", "D Photo+Dep+Etch (Dep·Etch 6개월 뒤 발주)"):
            r = simulate_plan(plan, PLANS[plan], caps, base_margin, "기준", aa)
            sens.append({"plan": f"{plan[0]} (수요 {target}로트에서 멈춤)", "price_case": "기준", "margin_won": base_margin,
                         "npv_eok": r.npv_won / EOK, "payback_month": r.payback_m if r.payback_m is not None else "",
                         "breakeven_margin_won": breakeven_margin(r.orders, caps, "기준", aa)})
    write_csv(OUT / "capex_sensitivity.csv", sens)

    # 4. 증설하지 않을 때의 비용 (투입량별)
    no_rows = []
    for s in range(a["base_starts"], a["target_starts"] + 1):
        lost = max(0, s - base_s) * wpm
        cur = by.get((s, "현재"))
        best = by.get((s, "Photo+1·Dep+1·Etch+1"))
        no_rows.append({"demand_starts": s, "starts_without_expansion": min(s, base_s),
                        "lost_wafers_per_month": lost, "lost_margin_eok_per_month": lost * base_margin / EOK,
                        "ct_now_h": cur["cycle_time_h"] if cur else "불안정",
                        "qtime_now": cur["qtime_violation_rate"] if cur else "",
                        "ct_all_three_h": best["cycle_time_h"] if best else ""})
    write_csv(OUT / "capex_no_expansion.csv", no_rows)

    # 출력
    print("== R3-1 CAPEX·ROI (시나리오 1 시뮬레이션 결과 재사용, 새 시뮬레이션 없음) ==")
    print(f"  {'조합':<22}{'투자(억)':>9}{'최대투입':>8}{'(X기준)':>8}{'증산 장/월':>11}{'원가 원/장':>12}{'회수(월)':>9}")
    for r in opt_rows:
        print(f"  {r['config']:<22}{r['capex_base_eok']:>9.0f}{r['max_starts']:>8}{str(r['max_starts_xfactor']):>8}"
              f"{r['incremental_wafers_per_month']:>11.0f}{r['fleet_cost_per_wafer_won']:>12,.0f}"
              f"{r['simple_payback_months_after_install']:>9.1f}")
    print("  발주 계획 (기준 가격, 공헌이익 150만 원/장, 할인율 10%, 60개월):")
    for r in plan_rows:
        be = r["breakeven_margin_won"]
        print(f"    {r['plan']:<40} 투자 {r['capex_eok']:>5.0f}억  NPV {r['npv_eok']:>7.0f}억  회수 {r['payback_month']!s:>3}개월"
              f"  못 채운 수요 {r['lost_wafers_5y']:>8,.0f}장" + (f"  손익분기 {be / 1e4:,.0f}만 원/장" if be != "" else ""))
    plot(monthly_rows)
    print(f"결과: {OUT}")


def plot(monthly_rows: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, TEXT, TEXT_2, korean_font

    series = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]  # dataviz 기본 팔레트 1~5번
    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.4), dpi=120)
    names = [n for n in PLANS if n != BASELINE_PLAN]
    for color, n in zip(series, names):
        rows = [r for r in monthly_rows if r["plan"] == n]
        ax1.plot([r["month"] for r in rows], [r["cumulative_eok"] for r in rows], color=color, lw=2, label=n)
        ax2.step([r["month"] for r in rows], [r["starts"] for r in rows], where="post", color=color, lw=2)
    dem = [r for r in monthly_rows if r["plan"] == BASELINE_PLAN]
    ax2.step([r["month"] for r in dem], [r["demand"] for r in dem], where="post", color=TEXT_2, lw=1, ls="--")
    ax2.step([r["month"] for r in dem], [r["starts"] for r in dem], where="post", color=TEXT_2, lw=1)
    ax2.annotate("수요", (2, 26.6), color=TEXT_2, fontsize=9)
    ax2.annotate("증설 안 함", (30, 23.15), color=TEXT_2, fontsize=9)
    ax1.axhline(0, color=TEXT_2, lw=1)
    ax1.set_title("누적 증분 현금흐름 (억 원, 기준 가정)", color=TEXT, loc="left", fontsize=11)
    ax1.set_xlabel("결정 뒤 개월")
    ax2.set_title("월별 하루 투입 (로트)", color=TEXT, loc="left", fontsize=11)
    ax2.set_xlabel("결정 뒤 개월")
    for ax in (ax1, ax2):
        ax.grid(True, color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    ax1.legend(frameon=False, loc="upper left", labelcolor=TEXT, fontsize=8)
    fig.text(0.01, 0.01, "합성 파라미터와 가정 금액 (docs/scenarios/R3_CAPEX_ROI.md 2장). 공헌이익 150만 원/장, 할인율 10%.",
             color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(OUT / "capex_cashflow.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
