"""Capacity 계산: 그룹별 가동률, 필요 대수, 먼저 막히는 그룹, 증설 계획.

docs/FAB_MODEL.md 6장의 손계산을 코드로 옮긴 것이다.
가동률 u = 하루 필요 가공 시간 / (대수 × 1,440분 × 가용률 A)
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from params import MIN_PER_DAY, availability, minutes_per_lot, visits


@dataclass(frozen=True)
class GroupCapacity:
    group: str
    tools: int
    availability: float
    load_min_per_day: float      # 하루 필요 가공 시간 (분)
    capacity_min_per_day: float  # 하루 가용 시간 (분)
    utilization: float
    required_tools: int          # 가동률 상한을 지키는 최소 대수
    saturation_starts: float     # 가동률 100%가 되는 하루 투입 로트 수
    limit_starts: float          # 가동률 상한에 닿는 하루 투입 로트 수


def load_per_day(params: dict, group: str, starts: float, batch_lots: int | None = None) -> float:
    g = params["groups"][group]
    return starts * visits(params, group) * minutes_per_lot(g, batch_lots)


def tool_capacity_per_day(params: dict, group: str) -> float:
    """설비 1대의 하루 가용 시간(분)."""
    return MIN_PER_DAY * availability(params["groups"][group])


def utilization(params: dict, group: str, starts: float, tools: int | None = None,
                batch_lots: int | None = None) -> float:
    g = params["groups"][group]
    n = g["tools"] if tools is None else tools
    return load_per_day(params, group, starts, batch_lots) / (n * tool_capacity_per_day(params, group))


def required_tools(params: dict, group: str, starts: float, max_util: float | None = None,
                   batch_lots: int | None = None) -> int:
    """가동률이 max_util 이하가 되는 최소 대수. 배치 설비의 리던던시처럼 최소 1대."""
    u_max = params["planning"]["max_utilization"] if max_util is None else max_util
    need = load_per_day(params, group, starts, batch_lots) / (tool_capacity_per_day(params, group) * u_max)
    # 부동소수점 오차로 딱 맞는 값이 한 대 더 올라가지 않게 작은 여유를 둔다
    return max(1, math.ceil(need - 1e-9))


def group_capacity(params: dict, group: str, starts: float, max_util: float | None = None,
                   batch_lots: int | None = None) -> GroupCapacity:
    g = params["groups"][group]
    u_max = params["planning"]["max_utilization"] if max_util is None else max_util
    load = load_per_day(params, group, starts, batch_lots)
    cap = g["tools"] * tool_capacity_per_day(params, group)
    per_start = visits(params, group) * minutes_per_lot(g, batch_lots)
    return GroupCapacity(
        group=group,
        tools=g["tools"],
        availability=availability(g),
        load_min_per_day=load,
        capacity_min_per_day=cap,
        utilization=load / cap,
        required_tools=required_tools(params, group, starts, u_max, batch_lots),
        saturation_starts=cap / per_start,
        limit_starts=u_max * cap / per_start,
    )


def capacity_table(params: dict, starts: float | None = None) -> list[GroupCapacity]:
    s = params["release"]["lots_per_day"] if starts is None else starts
    return [group_capacity(params, g, s) for g in params["groups"]]


def bottleneck(params: dict, starts: float | None = None) -> GroupCapacity:
    """가동률이 가장 높은 그룹 (투입을 늘리면 가장 먼저 막힌다)."""
    return max(capacity_table(params, starts), key=lambda c: c.utilization)


def expansion_plan(params: dict, starts_list: list[int], max_util: float | None = None) -> list[dict]:
    """투입량별로 그룹마다 몇 대가 필요하고 지금보다 몇 대를 더 사야 하는지."""
    rows = []
    for s in starts_list:
        row = {"starts_per_day": s}
        for g, spec in params["groups"].items():
            need = required_tools(params, g, s, max_util)
            row[g] = need
            row[f"{g}_add"] = max(0, need - spec["tools"])
        rows.append(row)
    return rows


def first_expansions(params: dict, starts_list: list[int], max_util: float | None = None) -> list[tuple[int, str, int]]:
    """(투입량, 그룹, 추가 대수 누계): 투입을 차례로 늘릴 때 처음으로 대수가 모자라는 시점."""
    events = []
    have = {g: spec["tools"] for g, spec in params["groups"].items()}
    for row in expansion_plan(params, starts_list, max_util):
        for g in params["groups"]:
            if row[g] > have[g]:
                events.append((row["starts_per_day"], g, row[g] - params["groups"][g]["tools"]))
                have[g] = row[g]
    return events
