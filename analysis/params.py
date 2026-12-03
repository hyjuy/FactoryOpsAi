"""fab_params.yaml을 읽고 가용률 같은 기본 값을 계산한다."""
from __future__ import annotations

from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parent / "fab_params.yaml"
MIN_PER_DAY = 1440.0


def load_params(path: str | Path = DEFAULT_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def route(params: dict) -> list[str]:
    """15단계 공정 경로 (그룹 이름 목록)."""
    r = params["route"]
    return list(r["steps_per_layer"]) * r["layers"]


def visits(params: dict, group: str) -> int:
    """로트 하나가 그룹을 지나는 횟수."""
    return route(params).count(group)


def scheduled_down_fraction(group: dict) -> float:
    """계획 정지(PM) 비율 = Σ PM 시간 / PM 주기."""
    return sum(pm["duration_h"] / pm["interval_h"] for pm in group.get("pm", []))


def availability(group: dict) -> float:
    """가용률 A = (1 - 계획 정지 비율) × MTBF / (MTBF + MTTR)."""
    up = group["mtbf_h"] / (group["mtbf_h"] + group["mttr_h"])
    return (1.0 - scheduled_down_fraction(group)) * up


def minutes_per_lot(group: dict, batch_lots: int | None = None) -> float:
    """로트 1개가 그룹에서 차지하는 설비 시간(분). 배치 설비는 배치 시간을 로트 수로 나눈다."""
    if "batch" in group:
        k = batch_lots if batch_lots is not None else group["batch"]["max_lots"]
        return group["process_min"] / k
    return float(group["process_min"])
