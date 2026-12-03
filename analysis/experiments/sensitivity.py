"""민감도 분석 (계획서 3장 원칙 4): 주요 가정을 바꿔도 시나리오 1의 결론이 유지되는가.

시나리오 1의 결론: "하루 24로트로 늘리기 전에 Photo 1대를 추가하고, 그다음 Deposition, Etch 순서로 추가한다."
이 결론을 세 가지 판정으로 나눠 확인한다.

1. 순서: 손계산으로 투입을 늘릴 때 Photo → Deposition → Etch 순서로 대수가 모자라는가
2. 효과: 결정 시점(하루 24로트)에 Photo 1대 추가가 사이클 타임을 의미 있게 줄이는가 (시뮬레이션, 같은 시드끼리 짝지어 비교)
3. 다음 병목: Photo를 늘린 뒤 시뮬레이션에서 가동률이 가장 높은 그룹이 Deposition인가

가정 하나씩 낮은 값과 높은 값으로 바꾸고(one-at-a-time), 나머지는 기준값으로 둔다.

실행 (저장소 루트에서): python analysis/experiments/sensitivity.py [--reps 10] [--workers 6] [--quick]
결과: analysis/output/sensitivity/ 의 sensitivity_runs.csv, sensitivity_summary.csv, crossover.csv, tornado.png
"""
from __future__ import annotations

import argparse
import copy
import math
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ANALYSIS = Path(__file__).resolve().parents[1]
if str(ANALYSIS) not in sys.path:
    sys.path.insert(0, str(ANALYSIS))

from capacity import first_expansions, group_capacity  # noqa: E402
from params import load_params  # noqa: E402

from experiments.s1_capacity_sim import (is_stable, paired_diff, run_jobs, variant,  # noqa: E402
                                         write_csv)

OUT = ANALYSIS / "output" / "sensitivity"
DECISION_STARTS = 24          # 결론이 말하는 결정 시점 (하루 투입 로트)
EXPECTED_ORDER = ["Photo", "Deposition", "Etch"]
MEANINGFUL_CT_H = 2.0         # Photo 1대 추가 효과가 이보다 크면 "의미 있다"로 본다 (가정, 기준 CT의 약 10%)


# ---- 가정 바꾸기 ----

def scale_groups(params: dict, key: str, factor: float, groups: list[str] | None = None) -> dict:
    """그룹 파라미터(mtbf_h, mttr_h, process_min 등)에 배수를 곱한 사본."""
    p = copy.deepcopy(params)
    for g, spec in p["groups"].items():
        if (groups is None or g in groups) and key in spec:
            spec[key] = spec[key] * factor
    return p


def set_clean_min_batch(params: dict, n: int) -> dict:
    p = copy.deepcopy(params)
    p["groups"]["Clean"]["batch"]["min_lots"] = int(n)
    return p


def set_cv(params: dict, cv: float) -> dict:
    p = copy.deepcopy(params)
    p["process_time_cv"] = cv
    return p


@dataclass(frozen=True)
class Factor:
    key: str
    label: str
    base: float
    low: float
    high: float
    unit: str
    apply: Callable[[dict, float], dict]   # (기준 파라미터, 값) → 바꾼 파라미터 (투입량은 따로)

    def level_label(self, v: float) -> str:
        if self.unit == "×":
            return f"×{v:g}"
        return f"{v:g}{self.unit}"


def _starts(p: dict, v: float) -> dict:
    return variant(p, starts=v)


FACTORS = [
    Factor("starts", "하루 투입량", DECISION_STARTS, 23, 25, "로트", _starts),
    Factor("photo_pt", "Photo 처리 시간", 1.0, 0.9, 1.1, "×", lambda p, v: scale_groups(p, "process_min", v, ["Photo"])),
    Factor("mttr", "MTTR (전 그룹)", 1.0, 0.5, 1.5, "×", lambda p, v: scale_groups(p, "mttr_h", v)),
    Factor("mtbf", "MTBF (전 그룹)", 1.0, 0.5, 1.5, "×", lambda p, v: scale_groups(p, "mtbf_h", v)),
    Factor("cv", "처리 시간 변동 CV", 0.0289, 0.0, 0.0866, "", set_cv),
    Factor("clean_min", "Clean 최소 배치", 3, 2, 4, "로트", set_clean_min_batch),
    Factor("clean_pt", "Clean 배치 시간", 1.0, 0.9, 1.1, "×", lambda p, v: scale_groups(p, "process_min", v, ["Clean"])),
]


def scenarios(params: dict) -> list[dict]:
    """기준 1개 + 가정마다 낮은 값·높은 값. 투입량은 결정 시점으로 맞춘다 (투입량 가정 자체는 예외)."""
    out = [{"factor": "base", "label": "기준", "level": "base", "value": None,
            "params": variant(params, starts=DECISION_STARTS)}]
    for f in FACTORS:
        for level, v in (("low", f.low), ("high", f.high)):
            p = f.apply(params, v)
            if f.key != "starts":
                p = variant(p, starts=DECISION_STARTS)
            out.append({"factor": f.key, "label": f.label, "level": level, "value": v, "params": p})
    return out


# ---- 손계산 판정 ----

def expansion_order(params: dict, starts_range: range = range(20, 31)) -> list[tuple[int, str]]:
    """투입을 늘릴 때 처음으로 대수가 모자라는 (투입량, 그룹) 순서. Clean은 꽉 찬 배치 기준(손계산 기본)."""
    seen, order = set(), []
    for s, g, _ in first_expansions(params, list(starts_range)):
        if g not in seen:
            seen.add(g)
            order.append((s, g))
    return order


def order_holds(order: list[tuple[int, str]], expected: list[str] = EXPECTED_ORDER) -> bool:
    """처음 나오는 그룹들이 기대 순서(Photo → Deposition → Etch)와 같은가. 같은 투입량에서 함께 모자라면 순서는 대수 계산 순서를 따른다."""
    return [g for _, g in order][: len(expected)] == expected


def photo_limit_starts(params: dict) -> float:
    """Photo 가동률이 계획 상한(90%)에 닿는 하루 투입량 (손계산)."""
    return group_capacity(params, "Photo", params["release"]["lots_per_day"]).limit_starts


def crossover(params: dict, apply: Callable[[dict, float], dict], lo: float, hi: float,
              tol: float = 1e-4) -> float | None:
    """Photo가 더는 가장 먼저 막히는 그룹이 아니게 되는 가정 값 (이분법).

    Photo의 90% 도달 투입량과 다른 그룹 중 가장 이른 90% 도달 투입량이 같아지는 값이다. 구간 [lo, hi] 안에서
    순위가 안 바뀌면 None.
    """
    def gap(v: float) -> float:
        p = apply(params, v)
        s = p["release"]["lots_per_day"]
        others = [group_capacity(p, g, s).limit_starts for g in p["groups"] if g != "Photo"]
        return group_capacity(p, "Photo", s).limit_starts - min(others)

    a, b = lo, hi
    ga, gb = gap(a), gap(b)
    if ga == 0:
        return a
    if ga * gb > 0:
        return None
    while b - a > tol:
        m = (a + b) / 2
        gm = gap(m)
        if ga * gm <= 0:
            b, gb = m, gm
        else:
            a, ga = m, gm
    return (a + b) / 2


# ---- 시뮬레이션 판정 ----

def build_jobs(scens: list[dict], reps: int, run_h: float, warmup_h: float = 30 * 24) -> tuple[list[dict], list[dict]]:
    """시나리오마다 현재 대수(A)와 Photo+1(B)을 같은 시드로 돌리는 작업. 불안정한 조합은 건너뛰고 따로 돌려준다."""
    jobs, unstable = [], []
    for sc in scens:
        for config, add in (("현재", {}), ("Photo+1", {"Photo": 1})):
            p = variant(sc["params"], add=add)
            tag = {"factor": sc["factor"], "level": sc["level"], "config": config}
            if not is_stable(p):
                unstable.append(tag)
                continue
            for i in range(reps):
                jobs.append({"params": p, "seed": 1 + i, "warmup_h": warmup_h, "run_h": run_h, **tag})
    return jobs, unstable


def judge(rows: list[dict], scens: list[dict], unstable: list[dict], groups: list[str]) -> list[dict]:
    """시나리오마다 세 가지 판정과 숫자를 정리한다."""
    bad = {(u["factor"], u["level"], u["config"]) for u in unstable}
    out = []
    for sc in scens:
        f, lv = sc["factor"], sc["level"]

        def series(config: str, metric: str) -> list[float]:
            rs = sorted((r for r in rows if (r["factor"], r["level"], r["config"]) == (f, lv, config)),
                        key=lambda r: r["seed"])
            return [r[metric] for r in rs]

        a_unstable = (f, lv, "현재") in bad
        ct_a, ct_b = series("현재", "cycle_time_h"), series("Photo+1", "cycle_time_h")
        from sim import mean_ci

        row = {"factor": f, "label": sc["label"], "level": lv, "value": sc["value"]}
        row["ct_current_h"], row["ct_current_ci95"] = (mean_ci(ct_a) if ct_a else (math.inf, math.nan))
        row["ct_photo1_h"], row["ct_photo1_ci95"] = (mean_ci(ct_b) if ct_b else (math.nan, math.nan))
        if a_unstable:
            row["photo1_effect_h"], row["photo1_effect_ci95"] = math.inf, math.nan
        else:
            row["photo1_effect_h"], row["photo1_effect_ci95"] = paired_diff(ct_a, ct_b)
        # 다음 병목: Photo+1에서 Photo를 뺀 그룹 중 가동률이 가장 높은 그룹
        utils_b = {g: (sum(series("Photo+1", f"util_{g}")) / max(1, len(ct_b))) for g in groups}
        others = {g: u for g, u in utils_b.items() if g != "Photo"}
        row["next_bottleneck_sim"] = max(others, key=others.get) if ct_b else ""
        row["next_bottleneck_util"] = others.get(row["next_bottleneck_sim"], math.nan)
        row["photo_util_current"] = (sum(series("현재", "util_Photo")) / len(ct_a)) if ct_a else math.nan
        order = expansion_order(sc["params"])
        row["hand_order"] = " → ".join(f"{g}@{s}" for s, g in order[:3])
        row["photo_limit_starts"] = photo_limit_starts(sc["params"])
        lo_ci = row["photo1_effect_h"] - (row["photo1_effect_ci95"] if not math.isnan(row["photo1_effect_ci95"]) else 0)
        row["ok_order"] = order_holds(order)
        row["ok_effect"] = bool(lo_ci > 0 and row["photo1_effect_h"] >= MEANINGFUL_CT_H)
        row["ok_next"] = row["next_bottleneck_sim"] == "Deposition"
        out.append(row)
    return out


def tornado_rows(summary: list[dict], metric: str) -> list[dict]:
    """가정마다 (낮은 값 결과, 높은 값 결과, 폭)을 만들고 폭이 큰 순서로 정렬한다. 무한대는 폭을 무한대로 본다."""
    base = next(r[metric] for r in summary if r["factor"] == "base")
    out = []
    for f in FACTORS:
        lo = next(r[metric] for r in summary if r["factor"] == f.key and r["level"] == "low")
        hi = next(r[metric] for r in summary if r["factor"] == f.key and r["level"] == "high")
        swing = abs(hi - lo) if not (math.isinf(lo) or math.isinf(hi)) else math.inf
        out.append({"factor": f.key, "label": f.label, "low_label": f.level_label(f.low),
                    "high_label": f.level_label(f.high), "low": lo, "high": hi, "base": base, "swing": swing})
    return sorted(out, key=lambda r: r["swing"], reverse=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    p = load_params()
    reps = 2 if args.quick else args.reps
    run_h = (30 if args.quick else 180) * 24
    groups = list(p["groups"])

    scens = scenarios(p)
    jobs, unstable = build_jobs(scens, reps, run_h)
    t0 = time.time()
    rows = run_jobs(jobs, args.workers)
    print(f"== 민감도 분석: 시뮬레이션 {len(jobs)}회 (반복 {reps}, 측정 {run_h / 24:.0f}일), {time.time() - t0:.0f}초 ==")
    if unstable:
        print("  불안정(손계산 가동률 97% 이상)이라 시뮬레이션하지 않은 조합:",
              ", ".join(f"{u['factor']}/{u['level']}/{u['config']}" for u in unstable))
    summary = judge(rows, scens, unstable, groups)

    cross = []
    for f in FACTORS:
        if f.unit == "×":
            lo, hi = (0.3, 3.0)
            c = crossover(p, lambda q, v, f=f: variant(f.apply(q, v), starts=DECISION_STARTS), lo, hi)
            cross.append({"factor": f.key, "label": f.label, "photo_first_until": c})
    OUT.mkdir(parents=True, exist_ok=True)
    write_csv(OUT / "sensitivity_runs.csv", [{k: v for k, v in r.items() if k != "warmup_h"} for r in rows])
    write_csv(OUT / "sensitivity_summary.csv", summary)
    write_csv(OUT / "crossover.csv", cross)

    print(f"  {'가정':<16}{'값':>8}{'현재 CT':>16}{'Photo+1 CT':>16}{'효과(h)':>16}  다음 병목     손계산 순서  판정")
    for r in summary:
        f = next((x for x in FACTORS if x.key == r["factor"]), None)
        val = f.level_label(r["value"]) if f else "-"
        ok = "유지" if (r["ok_order"] and r["ok_effect"] and r["ok_next"]) else \
            "/".join(k for k, v in (("순서", r["ok_order"]), ("효과", r["ok_effect"]), ("다음", r["ok_next"])) if not v) + " 다름"
        print(f"  {r['label']:<16}{val:>8}{r['ct_current_h']:>9.1f} ± {r['ct_current_ci95']:<4.1f}"
              f"{r['ct_photo1_h']:>9.1f} ± {r['ct_photo1_ci95']:<4.1f}{r['photo1_effect_h']:>9.1f} ± {r['photo1_effect_ci95']:<4.1f}"
              f"  {r['next_bottleneck_sim']:<12}{r['hand_order']}  {ok}")
    for c in cross:
        print(f"  임계값: {c['label']} ×{c['photo_first_until']:.3f}에서 Photo와 다른 그룹의 90% 도달 투입량이 같아진다"
              if c["photo_first_until"] else f"  임계값: {c['label']} ×0.3~3.0 안에서 순위가 안 바뀐다")
    plot(summary)
    print(f"결과: {OUT}")


def plot(summary: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from run_capacity import GRID, TEXT, TEXT_2, korean_font

    low_c, high_c = "#257de0", "#f47230"   # dataviz 기본 팔레트 1·2번
    plt.rcParams.update({
        "font.family": korean_font(), "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), dpi=120)
    panels = [("photo1_effect_h", "24로트/일에서 Photo +1의 사이클 타임 감소 (시간)", 0.0),
              ("photo_limit_starts", "Photo 가동률 90% 도달 투입량 (로트/일, 손계산)", None)]
    for ax, (metric, title, _) in zip(axes, panels):
        rows = tornado_rows(summary, metric)
        base = rows[0]["base"]
        finite = [v for r in rows for v in (r["low"], r["high"]) if not math.isinf(v)] + [base]
        cap = max(finite) * 1.25 if metric == "photo1_effect_h" else max(finite) + 0.5
        lo_edge = min(finite) - (0.5 if metric != "photo1_effect_h" else 0)
        y = list(range(len(rows)))[::-1]
        for yi, r in zip(y, rows):
            for v, c, lab in ((r["low"], low_c, r["low_label"]), (r["high"], high_c, r["high_label"])):
                shown = min(v, cap)
                ax.barh(yi + (0.18 if c == low_c else -0.18), shown - base, left=base, height=0.34, color=c,
                        edgecolor="white", linewidth=1)
                txt = f"{lab}: 불안정(∞)" if math.isinf(v) else f"{lab}: {v:.1f}"
                ha = "left" if shown >= base else "right"
                ax.annotate(txt, (shown, yi + (0.18 if c == low_c else -0.18)), xytext=(3 if ha == "left" else -3, 0),
                            textcoords="offset points", va="center", ha=ha, fontsize=8, color=TEXT)
        ax.axvline(base, color=TEXT, lw=1)
        ax.set_yticks(y)
        ax.set_yticklabels([r["label"] for r in rows])
        ax.set_xlim(min(lo_edge, base) - (cap - base) * 0.35, cap + (cap - base) * 0.35)
        ax.set_title(title, color=TEXT, loc="left", fontsize=10)
        ax.grid(True, axis="x", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.annotate(f"기준 {base:.1f}", (base, len(rows) - 0.4), ha="center", fontsize=8, color=TEXT_2)
    from matplotlib.patches import Patch

    axes[0].legend(handles=[Patch(color=low_c, label="낮은 값"), Patch(color=high_c, label="높은 값")],
                   frameon=False, loc="lower right", labelcolor=TEXT, fontsize=9)
    fig.text(0.01, 0.01, "one-at-a-time 민감도. 시뮬레이션 반복 평균(같은 시드 짝지은 차이). 불안정 = 손계산 가동률 97% 이상, "
             "Photo를 늘리지 않으면 대기열이 끝없이 늘어난다. 합성 파라미터.", color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(OUT / "tornado.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
