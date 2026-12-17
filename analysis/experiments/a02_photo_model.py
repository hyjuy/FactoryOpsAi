"""A02: 포토 로트당 65분 모델과 WPH 기반 후보를 같은 시드로 비교한다.

실행 (저장소 루트에서): python analysis/experiments/a02_photo_model.py
결과: analysis/output/a02/ 의 static.csv, sim_replications.csv, sim_summary.csv

- 바꾸는 것은 Photo의 process_min과 대수뿐이다. 층 수, 투입량, 다른 그룹, 고장·PM은 그대로다
- 납기는 모든 안에서 기준과 같은 시간(1.8 × 15.5h = 27.9h)으로 고정한다
- 시뮬레이션: quality 조건, 시드 1..10, 예열 30일 + 180일
"""
from __future__ import annotations

import copy
import csv
import sys
from pathlib import Path

import yaml

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from capacity import capacity_table, required_tools  # noqa: E402
from params import load_params, route  # noqa: E402
from sim import SimConfig, mean_ci, simulate  # noqa: E402

OUT = ANALYSIS / "output" / "a02"
SEEDS = range(1, 11)
MIN_TOOLS = 2          # 그룹당 최소 2대 (FAB_MODEL의 SMT2020 규칙)
LOADS = (22, 24, 27)


def raw_process_min(params: dict) -> float:
    return sum(params["groups"][g]["process_min"] for g in route(params))


def candidate(params: dict, process_min: float, tools: int | None = None) -> dict:
    """원본은 두고 Photo만 바꾼 복사본. 납기 시간은 원본과 같게 둔다."""
    p = copy.deepcopy(params)
    p["groups"]["Photo"]["process_min"] = process_min
    if tools is not None:
        p["groups"]["Photo"]["tools"] = tools
    p["due_date"]["target_xfactor"] = params["due_date"]["target_xfactor"] * raw_process_min(params) / raw_process_min(p)
    return p


def cases(params: dict) -> list[dict]:
    """(안 이름, WPH, 부대시간, 설정). 후보마다 현재 대수(4)와 산정 대수 두 가지."""
    spec = yaml.safe_load((ANALYSIS / "photo_candidates.yaml").read_text(encoding="utf-8"))
    base = params["groups"]["Photo"]["process_min"]
    out = [{"case": "current65", "wph": "", "overhead_min": "", "params": params}]
    for wph in spec["wph"]:
        for ov in spec["overhead_min"]:
            t = ov + params["lot"]["wafers_per_lot"] * 60 / wph
            same = candidate(params, t)
            sized = max(MIN_TOOLS, required_tools(same, "Photo", 22))
            name = f"wph{wph}_ov{ov}"
            out.append({"case": name, "wph": wph, "overhead_min": ov, "params": same})
            if sized != params["groups"]["Photo"]["tools"]:
                out.append({"case": f"{name}_sized", "wph": wph, "overhead_min": ov,
                            "params": candidate(params, t, sized)})
    assert params["groups"]["Photo"]["process_min"] == base
    return out


def static_row(case: dict) -> dict:
    p = case["params"]
    table = {c.group: c for c in capacity_table(p, 22)}
    top = max(table.values(), key=lambda c: c.utilization)
    limit = min(table.values(), key=lambda c: c.limit_starts)
    row = {k: case[k] for k in ("case", "wph", "overhead_min")}
    row.update(photo_lot_min=round(p["groups"]["Photo"]["process_min"], 2), photo_tools=p["groups"]["Photo"]["tools"],
               photo_util=round(table["Photo"].utilization, 4), bottleneck=top.group,
               bottleneck_util=round(top.utilization, 4), limit_starts=round(limit.limit_starts, 2))
    for s in LOADS:
        row[f"photo_required_{s}"] = max(MIN_TOOLS, required_tools(p, "Photo", s))
    return row


def sim_rows(case: dict, seeds=SEEDS, **cfg) -> list[dict]:
    out = []
    for seed in seeds:
        r, _ = simulate(case["params"], SimConfig(seed=seed, quality=True, **cfg))
        row = {"case": case["case"], "seed": seed, "completed_per_day": r.throughput_per_day,
               "cycle_time_h": r.cycle_time_h, "wip": r.wip, "on_time_rate": r.on_time_rate,
               "qtime_violation_rate": r.qtime_violation_rate}
        row |= {f"util_{g}": u for g, u in r.utilization.items()}
        row |= {f"wait_h_{g}": w for g, w in r.mean_wait_h_by_group.items()}
        out.append(row)
    return out


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    params = load_params()
    OUT.mkdir(parents=True, exist_ok=True)
    all_cases = cases(params)
    _write(OUT / "static.csv", [static_row(c) for c in all_cases])
    reps, summary = [], []
    base = None
    for c in all_cases:
        rows = sim_rows(c)
        reps += rows
        base = base or rows
        s = {"case": c["case"]}
        for k in list(rows[0])[2:]:
            s[k], s[f"{k}_ci95"] = mean_ci([r[k] for r in rows])
            s[f"{k}_diff"], s[f"{k}_diff_ci95"] = mean_ci([r[k] - b[k] for r, b in zip(rows, base)])
        summary.append(s)
    _write(OUT / "sim_replications.csv", reps)
    _write(OUT / "sim_summary.csv", summary)
    for c, s in zip(all_cases, summary):
        st = static_row(c)
        print(f"{c['case']:22}{st['photo_lot_min']:7}{st['photo_tools']:3} u={st['photo_util']:.3f} {st['bottleneck']:10} "
              f"lim={st['limit_starts']:5} req={st['photo_required_22']}/{st['photo_required_24']}/{st['photo_required_27']} | "
              f"wip={s['wip']:.2f} ct={s['cycle_time_h']:.2f} done={s['completed_per_day']:.3f} "
              f"otd={s['on_time_rate']:.3f} q={s['qtime_violation_rate']:.4f} "
              f"dep_wait={s['wait_h_Deposition']:.2f} photo_wait={s['wait_h_Photo']:.2f}")


if __name__ == "__main__":
    main()
