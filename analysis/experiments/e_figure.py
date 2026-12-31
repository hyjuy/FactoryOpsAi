"""E2~E4 결과 그림 한 장. 실행: e2, e3, e4_vs_grape를 먼저 돌린 뒤 python analysis/experiments/e_figure.py"""
from pathlib import Path

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "analysis/output"
BLUE, INK, SOFT = "#2a78d6", "#1f1f1e", "#6b6a66"
plt.rcParams.update({"font.family": "Malgun Gothic", "axes.unicode_minus": False, "text.color": INK, "axes.labelcolor": SOFT,
                     "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#d5d4cf"})
t, a, g = (pd.read_csv(OUT / p) for p in ("e2/by_thickness.csv", "e3/by_attempt.csv", "e4/vs_grape.csv"))
fig, ax = plt.subplots(1, 3, figsize=(15, 4.6), gridspec_kw={"width_ratios": [1.3, .8, 1.1]})
mid = t.ref_um.str.extract(r"\((.*), (.*)\]").astype(float).mean(axis=1)
ax[0].bar(mid, t.jump_share * 100, width=.017, color=BLUE)
ax[0].set(title="계측: 남은 산화막이 0.42 µm보다 두꺼우면 튄다", xlabel="정상 두께 지도의 산화막 (µm)", ylabel="튄 지점 비율 (%)", ylim=(0, 108))
bars = ax[1].bar(a.attempt.astype(str) + "번째", a.success_rate * 100, width=.6, color=BLUE)
ax[1].bar_label(bars, [f"{s}/{n}" for s, n in zip(a.success, a.tries)], padding=3, color=INK)
ax[1].set(title="식각: 첫 점화는 거의 실패한다", ylabel="점화 성공률 (%)", ylim=(0, 112))
g = g.iloc[::-1]
bars = ax[2].barh(g.method, g.test_rmse_pct, height=.6, color=BLUE)
ax[2].bar_label(bars, [f"{v:.2f}%" for v in g.test_rmse_pct], padding=4, color=INK)
ax[2].set(title="증착: 다음 웨이퍼 두께 예측 오차 (작을수록 좋음)", xlabel="2024년 이후 RMSE (평균 두께의 %)", xlim=(0, 1.7))
for x in ax:
    x.title.set_fontsize(11.5)
    x.tick_params(length=0)
fig.tight_layout(w_pad=3)
fig.savefig(OUT / "e_equipment.png", dpi=130)
