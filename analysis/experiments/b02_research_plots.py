"""전처리 실험 그림 2장: 8월 21일 5번 웨이퍼의 OES 공백, 깊이 예측 오차 비교."""
import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.b02_research_preprocessing import load_cache  # noqa: E402

BLUE, GRAY, INK = "#2a78d6", "#b5b4ae", "#52514e"
plt.rcParams.update({"font.family": ["Malgun Gothic", "NanumGothic", "DejaVu Sans"], "axes.unicode_minus": False, "text.color": INK,
                     "axes.labelcolor": INK, "xtick.color": INK, "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False})
LABELS = {"legacy_seq_sensors": "12/16 기준 (잘못된 순번)", "legacy_seq_sensors_oes": "12/16 + OES (잘못된 순번)",
          "no_order_sensors": "센서만", "position_sensors": "로트 안 순번 + 센서", "base": "순번 + 센서 + 공정 시간 (채택)",
          "base_oes": "채택 + OES", "base_oes_interpolated": "채택 + OES, 공백 모두 보간", "base_oes_limited": "채택 + OES, 0.2초까지 보간",
          "base_oes_quality": "채택 + OES + 누락 표시", "base_oes_augmented": "채택 + OES, 증강 학습", "base_pls": "채택 입력 + PLS",
          "cycles_x_rate": "주기 수 × 주기당 식각량"}


def gap_figure(w, events, path):
    worst = events.loc[events.length_s.idxmax()]
    low, high = worst.start_s - 9, worst.end_s + 9
    near = events[(events.end_s > low) & (events.start_s < high)]
    clock = w["s"] + w["shift0"]
    fig, axes = plt.subplots(3, 1, figsize=(9, 6), sharex=True, constrained_layout=True)
    f = (w["traces"][0] + w["traces"][1]) / 2
    for ax, x, y, title in ((axes[0], clock, f, "OES F 발광 (배경 제거, 점 하나가 기록 하나)"),
                            (axes[1], w["t"], w["rf"], "장비 기록: RF 전력 (W)"),
                            (axes[2], w["t"], w["gas5"], "장비 기록: Gas5Flow (SF₆로 해석한 유량)")):
        keep = (x >= low) & (x <= high)
        ax.plot(x[keep], y[keep], ".", ms=3.5 if ax is axes[0] else 6, color=BLUE)
        ax.set_title(title, loc="left", fontsize=10)
        ax.set_ylim(min(0, y[keep].min()), y[keep].max() * 1.1)
        for row in near.itertuples():
            ax.axvspan(row.start_s, row.end_s, color=GRAY, alpha=.45, lw=0)
    axes[2].set_xlabel("장비 기록 기준 시각 (초). 회색: 0.2초 넘게 OES 기록이 없는 구간")
    fig.suptitle("8월 21일 5번 웨이퍼: OES가 비어도 장비 센서는 계속 기록됐다", fontsize=12)
    fig.savefig(path, dpi=130)


def depth_figure(summary, path):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.8), sharey=True, constrained_layout=True)
    for ax, mode, title in ((axes[0], "lot_holdout", "로트 하나씩 빼기 (88장)"), (axes[1], "chronological", "과거 로트 → 이후 로트 (39장)")):
        g = summary[summary.validation == mode].set_index("model").loc[list(LABELS)[::-1]]
        ax.barh([LABELS[m] for m in g.index], g.mae_um, height=.6, color=[BLUE if m == "base" else GRAY for m in g.index])
        for y, value in enumerate(g.mae_um):
            ax.text(value + .004, y, f"{value:.3f}", va="center", fontsize=9)
        ax.set_title(title, loc="left", fontsize=10)
        ax.set_xlabel("평균절대오차 (µm, 작을수록 좋음)")
        ax.set_xlim(0, .36)
    fig.savefig(path, dpi=130)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    key = ("2024-08-21", 5)
    w = load_cache(args.cache)[key]
    shifts = pd.read_csv(args.out.parent / "line_alignment_96.csv").set_index(["day", "wafer"]).shift_s
    w["shift0"] = float(shifts[key])
    events = pd.read_csv(args.out / "gap_events.csv")
    gap_figure(w, events[(events.day == key[0]) & (events.wafer == key[1])], args.out / "gap_wafer05.png")
    depth_figure(pd.read_csv(args.out / "depth_summary.csv"), args.out / "depth_mae.png")


if __name__ == "__main__":
    main()
