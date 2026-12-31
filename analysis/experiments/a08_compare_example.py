"""공동 인계 5: 시나리오 비교 교환 형식의 예시를 만든다 (포토 4대 → 5대). B 검토용 초안.

실행 (저장소 루트에서): python analysis/experiments/a08_compare_example.py
결과: analysis/output/a08_example/ 의 baseline_config.json, change_request.json, daily_results.csv, period_results.csv

A08 비교 실행기가 아니다. 입력 검증, 임의 변경 키, 실패 처리는 A08에서 만든다.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import sys
from pathlib import Path

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from experiments.a01_baseline import daily_balance  # noqa: E402
from params import load_params  # noqa: E402
from sim import SimConfig, summarize  # noqa: E402

OUT = ANALYSIS / "output" / "a08_example"
SEEDS = list(range(1, 11))
CONDITIONS = {"quality": True, "warmup_h": 30 * 24, "run_h": 180 * 24}
CHANGES = [{"key": "groups.Photo.tools", "old": 4, "new": 5}]
DAY = 1440.0


def model_version() -> str:
    """시뮬레이터 코드와 설정 파일 내용의 해시."""
    h = hashlib.sha256()
    for name in ("sim.py", "params.py", "fab_params.yaml"):
        h.update((ANALYSIS / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


def run_id(role: str, params: dict, seeds: list[int] = SEEDS, conditions: dict = CONDITIONS) -> str:
    body = json.dumps([model_version(), params, conditions, seeds], sort_keys=True, default=str)
    return f"{role}-{hashlib.sha256(body.encode()).hexdigest()[:10]}"


def apply_changes(params: dict, changes: list[dict]) -> dict:
    """원본은 두고 복사본을 바꾼다. old가 현재 값과 다르면 거부한다."""
    out = copy.deepcopy(params)
    for c in changes:
        *path, leaf = c["key"].split(".")
        node = out
        for k in path:
            node = node[k]
        if node[leaf] != c["old"]:
            raise ValueError(f"{c['key']}: old={c['old']}, 현재 값={node[leaf]}")
        node[leaf] = c["new"]
    return out


def run(params: dict, rid: str, seeds: list[int] = SEEDS,
        conditions: dict = CONDITIONS) -> tuple[list[dict], list[dict]]:
    """(일별 행, 시드별 기간 행)."""
    daily, period = [], []
    groups = list(params["groups"])
    for seed in seeds:
        seen = [0]      # 지금까지 읽은 대기 기록 수

        def probe(fab):
            waits = {g: [] for g in groups}
            start = fab.env.now - DAY
            for step, arrived, wait in fab.step_waits[seen[0]:]:
                if arrived + wait >= start:
                    waits[fab.route[step]].append(wait)
            seen[0] = len(fab.step_waits)
            live = [fab.route[l.step] for l in fab.lots if l.finish is None]
            row = {f"wip_{g}": live.count(g) for g in groups}
            row |= {f"wait_h_{g}": round(sum(v) / len(v) / 60, 4) if v else None for g, v in waits.items()}
            return row

        rows, fab = daily_balance(params, SimConfig(seed=seed, **conditions), probe)
        daily += [{"run_id": rid, "seed": seed, **r} for r in rows]
        r = summarize(fab)
        period.append({"run_id": rid, "seed": seed, "completed": r.lots_completed, "scrapped": r.lots_scrapped,
                       "on_time_rate": round(r.on_time_rate, 6), "qtime_checks": r.qtime_checks,
                       "qtime_violations": r.qtime_violations, "cycle_time_h": round(r.cycle_time_h, 4)})
    return daily, period


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    base = load_params()
    cand = apply_changes(base, CHANGES)
    ids = run_id("base", base), run_id("cand", cand)
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"schema": "compare/v0-draft", "model_version": model_version(), "seeds": SEEDS,
            "conditions": CONDITIONS, "warmup_days": 30, "run_days": 180}
    baseline = meta | {"run_id": ids[0], "params": base}
    request = meta | {"baseline_run_id": ids[0], "run_id": ids[1], "changes": CHANGES}
    for name, obj in (("baseline_config.json", baseline), ("change_request.json", request)):
        (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    daily, period = [], []
    for params, rid in ((base, ids[0]), (cand, ids[1])):
        d, p = run(params, rid)
        daily += d
        period += p
    _write(OUT / "daily_results.csv", daily)
    _write(OUT / "period_results.csv", period)
    print(meta["model_version"], ids)


if __name__ == "__main__":
    main()
