"""A08: 기준 설정을 복제해 일부 값만 바꾸고 두 실행을 비교한다. 교환 형식은 docs/scenarios/A08_COMPARE_FORMAT.md.

실행 (저장소 루트에서):
  python analysis/experiments/a08_compare.py --set groups.Photo.tools=5
  python analysis/experiments/a08_compare.py --set groups.Photo.mttr_h=5.88 --load 24 --out analysis/output/a08/x
결과: baseline_config.json, change_request.json, daily_results.csv, period_results.csv, summary.csv
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from experiments import a08_compare_example as ex  # noqa: E402
from params import load_params  # noqa: E402
from sim import mean_ci  # noqa: E402

# 바꿀 수 있는 키: (자료형, 하한 포함, 상한 포함)
ALLOWED = {
    "groups.Photo.tools": (int, 1, 10),
    "groups.Photo.mttr_h": (float, 0.1, 72.0),
    "groups.Clean.batch.min_lots": (int, 1, None),     # 상한은 그 설정의 max_lots
}
METRICS = ("completed", "scrapped", "on_time_rate", "qtime_violation_rate", "cycle_time_h", "wip_end", "wip_Photo",
           "wait_h_Photo", "wait_h_Clean")


class CompareError(ValueError):
    """A08_COMPARE_FORMAT.md 6장의 오류 형식."""

    def __init__(self, code: str, key: str, detail: str):
        super().__init__(f"{code}: {key}: {detail}")
        self.problem = {"title": "Invalid change", "status": 400, "detail": detail, "key": key, "code": code}


def current(params: dict, key: str):
    node = params
    for k in key.split("."):
        node = node[k]
    return node


def validate(params: dict, changes: list[dict]) -> None:
    if not changes:
        return
    seen = set()
    for c in changes:
        key, new = c["key"], c["new"]
        if key not in ALLOWED or key in seen:
            raise CompareError("unknown_key", key, f"바꿀 수 있는 키(한 번씩): {', '.join(ALLOWED)}")
        seen.add(key)
        kind, low, high = ALLOWED[key]
        if isinstance(new, bool) or not isinstance(new, (int,) if kind is int else (int, float)):
            raise CompareError("wrong_type", key, f"{kind.__name__} 값이어야 한다: {new!r}")
        high = current(params, "groups.Clean.batch.max_lots") if high is None else high
        if not low <= new <= high:      # NaN·무한대도 여기서 걸린다
            raise CompareError("out_of_range", key, f"{low}~{high} 범위: {new}")
        if c["old"] != current(params, key):
            raise CompareError("old_value_mismatch", key, f"old={c['old']} 이지만 현재 값은 {current(params, key)}")


def validate_load(load: float) -> None:
    key = "release.lots_per_day"
    if isinstance(load, bool) or not isinstance(load, (int, float)):
        raise CompareError("wrong_type", key, f"숫자여야 한다: {load!r}")
    if not 1 <= load <= 40:
        raise CompareError("out_of_range", key, f"1~40 범위: {load}")


def seed_metrics(daily: list[dict], period: list[dict]) -> dict[int, dict]:
    """시드 → 기간 지표. 완료·폐기는 로트/일, 재공·대기는 일별 값의 평균."""
    out = {}
    for row in period:
        days = [d for d in daily if d["seed"] == row["seed"]]
        m = {k: row[k] / len(days) for k in ("completed", "scrapped")}
        m |= {k: row[k] for k in ("on_time_rate", "cycle_time_h")}
        m["qtime_violation_rate"] = row["qtime_violations"] / row["qtime_checks"] if row["qtime_checks"] else 0.0
        for k in ("wip_end", "wip_Photo", "wait_h_Photo", "wait_h_Clean"):
            vals = [d[k] for d in days if d[k] is not None]
            m[k] = sum(vals) / len(vals) if vals else math.nan
        out[row["seed"]] = m
    return out


def compare(changes: list[dict], out: Path, load: float = 22, seeds: list[int] | None = None,
            conditions: dict | None = None) -> list[dict]:
    """입력을 모두 검사한 뒤에만 실행하고 쓴다. 부하는 두 실행에 똑같이 적용한다. 지표별 요약을 돌려준다."""
    base = load_params()
    validate(base, changes)
    validate_load(load)
    base["release"]["lots_per_day"] = load
    cand = ex.apply_changes(base, changes)
    seeds, conditions = list(seeds or ex.SEEDS), dict(conditions or ex.CONDITIONS)
    days = int(conditions["run_h"] // 24)
    ids = ex.run_id("base", base, seeds, conditions), ex.run_id("cand", cand, seeds, conditions)
    (bd, bp), (cd, cp) = ex.run(base, ids[0], seeds, conditions), ex.run(cand, ids[1], seeds, conditions)

    a, b = seed_metrics(bd, bp), seed_metrics(cd, cp)
    summary = []
    for k in METRICS:
        bm, _ = mean_ci([a[s][k] for s in seeds])
        cm, _ = mean_ci([b[s][k] for s in seeds])
        diff, ci = mean_ci([b[s][k] - a[s][k] for s in seeds])
        summary.append({"metric": k, "baseline": bm, "candidate": cm, "diff": diff, "diff_ci95": ci})

    out.mkdir(parents=True, exist_ok=True)
    meta = {"schema": "compare/v0-draft", "model_version": ex.model_version(), "seeds": seeds,
            "conditions": conditions, "warmup_days": int(conditions["warmup_h"] // 24), "run_days": days}
    for name, obj in (("baseline_config.json", meta | {"run_id": ids[0], "params": base}),
                      ("change_request.json", meta | {"baseline_run_id": ids[0], "run_id": ids[1],
                                                      "changes": changes})):
        (out / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    ex._write(out / "daily_results.csv", bd + cd)
    ex._write(out / "period_results.csv", bp + cp)
    ex._write(out / "summary.csv", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", dest="sets")
    ap.add_argument("--load", type=float, default=22)
    ap.add_argument("--out", type=Path, default=ANALYSIS / "output" / "a08" / "latest")
    args = ap.parse_args(argv)
    base = load_params()
    try:
        changes = []
        for item in args.sets:
            key, _, text = item.partition("=")
            try:
                new = json.loads(text)
            except json.JSONDecodeError:
                raise CompareError("wrong_type", key, f"숫자가 아니다: {text!r}") from None
            changes.append({"key": key, "old": current(base, key) if key in ALLOWED else None, "new": new})
        for row in compare(changes, args.out, args.load):
            print(f"{row['metric']:22}{row['baseline']:10.3f}{row['candidate']:10.3f}{row['diff']:+10.3f} "
                  f"±{row['diff_ci95']:.3f}")
    except CompareError as e:
        print(json.dumps(e.problem, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
