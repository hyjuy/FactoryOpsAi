"""A01 기준선 재현: 하루 22로트의 투입·정상 완료·폐기·재공 수지를 일별로 대조한다.

실행 (저장소 루트에서): python analysis/experiments/a01_baseline.py
결과: analysis/output/a01/daily_balance.csv, summary.csv

- 예열 30일 제외, 측정 180일, 시드 1..10
- 구간은 [시작, 끝): 시작 시각의 사건은 그 구간에, 끝 시각의 사건은 다음 구간에 속한다
- 재공은 하루 경계에서 시뮬레이터의 카운터(fab.wip)를 읽고, 투입·완료·폐기는 로트 기록으로 센다
- 출하 기록은 모델에 없으므로 '정상 완료'만 센다 (출하량 아님)
"""
from __future__ import annotations

import csv
import sys
from bisect import bisect_left
from pathlib import Path

import numpy as np

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from params import load_params  # noqa: E402
from sim import Fab, SimConfig, mean_ci, summarize  # noqa: E402

OUT = ANALYSIS / "output" / "a01"
SEEDS = range(1, 11)
CONDITIONS = {  # 이름 → SimConfig 추가 인자
    "base": {},                                                  # run_sim.py 기준 (품질 판정 없음)
    "quality": {"quality": True},                                # 불량 → 재작업·폐기
    "quality_minor": {"quality": True, "minor_stops": True},     # R3-2 OEE 기준
}
DAY = 1440.0


def daily_balance(params: dict, cfg: SimConfig, probe=None):
    """(일별 행 목록, fab). 행: day, wip_start, released, completed, scrapped, wip_end, diff.

    probe(fab)를 주면 하루 끝마다 호출해 돌려준 dict를 그날 행에 더한다.
    """
    fab = Fab(params, cfg)
    days = round(cfg.run_h / 24)
    edges = [cfg.warmup_min + i * DAY for i in range(days + 1)]
    wip, extra = [], []
    for t in edges[:-1]:
        if t > fab.env.now:
            fab.env.run(until=t)          # 시각 t의 사건은 아직 처리하지 않은 상태
        if probe and t > edges[0]:
            extra.append(probe(fab))
        wip.append(fab.wip)
    fab.run()                             # 끝 시각까지 실행하고 설비 상태를 닫는다
    wip.append(fab.wip)
    if probe:
        extra.append(probe(fab))

    released = sorted(l.release for l in fab.lots)
    done = sorted(l.finish for l in fab.lots if l.finish is not None and not l.scrapped)
    scrap = sorted(l.finish for l in fab.lots if l.finish is not None and l.scrapped)

    def count(times, a, b):
        return bisect_left(times, b) - bisect_left(times, a)

    rows = []
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        r = {"day": i + 1, "wip_start": wip[i], "released": count(released, a, b),
             "completed": count(done, a, b), "scrapped": count(scrap, a, b), "wip_end": wip[i + 1]}
        r["diff"] = r["wip_start"] + r["released"] - r["completed"] - r["scrapped"] - r["wip_end"]
        rows.append(r | extra[i] if probe else r)
    return rows, fab


def period_summary(rows: list[dict], fab: Fab) -> dict:
    res = summarize(fab)
    s = {k: sum(r[k] for r in rows) for k in ("released", "completed", "scrapped")}
    s.update(wip_start=rows[0]["wip_start"], wip_end=rows[-1]["wip_end"])
    s["diff"] = s["wip_start"] + s["released"] - s["completed"] - s["scrapped"] - s["wip_end"]
    s["max_abs_daily_diff"] = max(abs(r["diff"]) for r in rows)
    s["summarize_completed"], s["summarize_scrapped"] = res.lots_completed, res.lots_scrapped
    s["reworks"] = res.reworks
    s["throughput_per_day"] = res.throughput_per_day
    s["cycle_time_h"] = res.cycle_time_h
    s["mean_wip"] = res.wip
    s["wip_slope_per_day"] = float(np.polyfit([r["day"] for r in rows], [r["wip_end"] for r in rows], 1)[0])
    return s


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    params = load_params()
    OUT.mkdir(parents=True, exist_ok=True)
    daily, summary = [], []
    for name, kw in CONDITIONS.items():
        for seed in SEEDS:
            rows, fab = daily_balance(params, SimConfig(seed=seed, **kw))
            daily += [{"condition": name, "seed": seed, **r} for r in rows]
            summary.append({"condition": name, "seed": seed, **period_summary(rows, fab)})
    _write(OUT / "daily_balance.csv", daily)
    _write(OUT / "summary.csv", summary)
    for name in CONDITIONS:
        sel = [s for s in summary if s["condition"] == name]
        print(f"== {name} (시드 {len(sel)}개 평균)")
        for k in ("wip_start", "released", "completed", "scrapped", "wip_end", "reworks",
                  "throughput_per_day", "cycle_time_h", "mean_wip", "wip_slope_per_day"):
            m, h = mean_ci([s[k] for s in sel])
            print(f"  {k:<20}{m:10.3f} ± {h:.3f}")
        print("  수지 차이 최대:", max(s["max_abs_daily_diff"] for s in sel),
              "/ summarize()와 다른 시드:",
              [s["seed"] for s in sel if (s["completed"], s["scrapped"]) !=
               (s["summarize_completed"], s["summarize_scrapped"])])


if __name__ == "__main__":
    main()
