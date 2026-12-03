"""Capacity 계산과 Operating Curve를 실행해 결과를 analysis/output/ 에 쓴다.

실행 (저장소 루트에서): python analysis/run_capacity.py
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capacity import capacity_table, expansion_plan, first_expansions, utilization  # noqa: E402
from opcurve import estimate, operating_curve, with_starts, with_tools  # noqa: E402
from params import load_params  # noqa: E402

OUT = Path(__file__).resolve().parent / "output"

# 차트 색 (dataviz 기본 팔레트 1~3번, 밝은 배경)
SERIES = ["#257de0", "#f47230", "#00b894"]
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e5e5e5"


def fmt_ct(est) -> str:
    return f"{est.cycle_time_min / 60:.1f}h (X={est.x_factor:.2f})"


def main() -> None:
    p = load_params()
    OUT.mkdir(exist_ok=True)
    base = p["release"]["lots_per_day"]
    u_max = p["planning"]["max_utilization"]

    print(f"== 하루 {base}로트 투입 시 그룹별 Capacity (가동률 상한 {u_max:.0%}) ==")
    print(f"{'그룹':<11}{'대수':>4}{'가용률':>8}{'가동률':>8}{'필요대수':>8}{'90%한계':>9}{'100%한계':>9}")
    for c in capacity_table(p):
        print(f"{c.group:<11}{c.tools:>4}{c.availability:>8.4f}{c.utilization:>8.1%}"
              f"{c.required_tools:>8}{c.limit_starts:>9.1f}{c.saturation_starts:>9.1f}")
    print(f"Clean 최소 배치(3로트)로 돌 때 가동률: {utilization(p, 'Clean', base, batch_lots=3):.1%}")

    starts_list = list(range(base, 31))
    plan = expansion_plan(p, starts_list)
    with open(OUT / "capacity_plan.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(plan[0].keys()))
        w.writeheader()
        w.writerows(plan)
    print("\n== 투입을 늘릴 때 처음으로 대수가 모자라는 시점 ==")
    events = first_expansions(p, starts_list)
    for s, g, add in events:
        print(f"  {s}로트/일: {g} +{add}대 필요")

    # 증설 여부에 따른 사이클 타임 (근사)
    print("\n== 사이클 타임 근사 (Kingman G/G/m + 재진입 linking) ==")
    configs = {
        "현재": {},
        "Photo +1": {"Photo": p["groups"]["Photo"]["tools"] + 1},
        "Photo +1, Deposition +1": {"Photo": p["groups"]["Photo"]["tools"] + 1,
                                    "Deposition": p["groups"]["Deposition"]["tools"] + 1},
    }
    rows = []
    for s in [base, base + 1, base + 2, base + 3]:
        line = [f"{s}로트/일"]
        for name, tools in configs.items():
            e = estimate(with_starts(with_tools(p, tools), s))
            line.append(f"{name}: {fmt_ct(e)}")
            rows.append({"starts_per_day": s, "config": name, "cycle_time_h": round(e.cycle_time_min / 60, 2),
                         "x_factor": round(e.x_factor, 3), "bottleneck": e.bottleneck.group,
                         "bottleneck_util": round(e.bottleneck.utilization, 4)})
        print("  " + " | ".join(line))
    with open(OUT / "cycle_time_by_config.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    e0 = estimate(p)
    print(f"\n기준({base}로트/일) 그룹별 방문 1회 대기 시간:")
    for q in e0.groups.values():
        print(f"  {q.group:<11} u={q.utilization:.3f} ca²={q.ca2:.2f} ce²={q.ce2:.2f} "
              f"te={q.te_min:.1f}분 대기={q.wait_min / 60:.2f}h")

    plot(p, configs)
    print(f"\n결과: {OUT}")


def korean_font() -> list[str]:
    """설치된 한글 글꼴 하나와 기본 글꼴. 한글 글꼴이 없으면 글자가 깨지지만 그림은 만든다."""
    from matplotlib import font_manager

    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in ["Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans KR"]:
        if name in installed:
            return [name, "DejaVu Sans"]
    return ["DejaVu Sans"]


def plot(p: dict, configs: dict) -> None:
    plt.rcParams.update({
        "font.family": korean_font(),
        "axes.unicode_minus": False,
        "axes.edgecolor": TEXT_2, "axes.labelcolor": TEXT, "xtick.color": TEXT_2, "ytick.color": TEXT_2,
        "axes.spines.top": False, "axes.spines.right": False,
    })
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8), dpi=120)
    base = p["release"]["lots_per_day"]

    for color, (name, tools) in zip(SERIES, configs.items()):
        pc = with_tools(p, tools)
        xs = [s / 10 for s in range(80, 400)]
        curve = [e for e in operating_curve(pc, xs) if e.bottleneck.utilization < 0.985]
        s_vals = [e.starts_per_day for e in curve]
        ct_days = [e.cycle_time_min / 1440 for e in curve]
        ax1.plot(s_vals, ct_days, color=color, lw=2, label=name)
        ax1.annotate(name, (s_vals[-1], ct_days[-1]), xytext=(4, 0), textcoords="offset points",
                     color=TEXT, fontsize=9, va="center")
        # 오른쪽: 병목 가동률 대 X-factor
        if name == "현재":
            ax2.plot([e.bottleneck.utilization * 100 for e in curve], [e.x_factor for e in curve],
                     color=color, lw=2)
    e0 = estimate(p)
    ax1.plot([base], [e0.cycle_time_min / 1440], "o", ms=8, color=SERIES[0], mec="white", mew=2)
    ax1.annotate(f"기준 {base}로트/일\n{e0.cycle_time_min / 1440:.1f}일", (base, e0.cycle_time_min / 1440),
                 xytext=(-10, 12), textcoords="offset points", ha="right", color=TEXT, fontsize=9)
    ax1.set_xlabel("하루 투입 (로트)")
    ax1.set_ylabel("사이클 타임 (일)")
    ax1.set_title("투입량과 사이클 타임: 증설 여부별", color=TEXT, loc="left", fontsize=11)
    ax1.set_ylim(0, 8)
    ax1.legend(frameon=False, loc="upper left", labelcolor=TEXT)

    ax2.plot([e0.bottleneck.utilization * 100], [e0.x_factor], "o", ms=8, color=SERIES[0], mec="white", mew=2)
    ax2.annotate(f"기준: Photo {e0.bottleneck.utilization:.1%}, X={e0.x_factor:.2f}",
                 (e0.bottleneck.utilization * 100, e0.x_factor), xytext=(-10, 10), textcoords="offset points",
                 ha="right", color=TEXT, fontsize=9)
    ax2.axvline(p["planning"]["max_utilization"] * 100, color=TEXT_2, lw=1, ls="--")
    ax2.annotate("증설 기준 90%", (p["planning"]["max_utilization"] * 100, 1.2), xytext=(-4, 0),
                 textcoords="offset points", ha="right", color=TEXT_2, fontsize=9)
    ax2.set_xlabel("병목(Photo) 가동률 (%)")
    ax2.set_ylabel("X-factor (사이클 타임 / 순수 가공 시간)")
    ax2.set_title("Operating Curve (현재 대수)", color=TEXT, loc="left", fontsize=11)
    ax2.set_ylim(0, 12)
    for ax in (ax1, ax2):
        ax.grid(True, color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    fig.text(0.01, 0.01, "근사식: Kingman G/G/m + linking equation (Factory Physics). 합성 파라미터(docs/FAB_MODEL.md) 기준.",
             color=TEXT_2, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "operating_curve.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
