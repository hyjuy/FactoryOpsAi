"""Operating Curve: 가동률과 사이클 타임의 관계를 대기행렬 근사식으로 계산한다.

근사식 (Hopp & Spearman, Factory Physics):
- 유효 처리 시간 te = t0 / A
- 유효 처리 시간 변동 ce² = c0² + Σ_k (1 + cr_k²) · A_k · (1 − A_k) · mr_k / t0
    정지 원인 k마다 (고장: 지수분포 수리 cr²=1, PM: 고정 시간 cr²=0) 더한다.
    A_k = 원인 k만 있을 때의 가용률, mr_k = 평균 정지 시간
- G/G/m 대기 시간 (Sakasegawa / Kingman 확장)
    CTq = (ca² + ce²)/2 · u^(√(2(m+1)) − 1) / (m(1 − u)) · te
- 출발 흐름 변동 (linking equation)
    cd² = 1 + (1 − u²)(ca² − 1) + u²(ce² − 1)/√m
- 배치 설비: 배치 크기 k로 꽉 찬다고 보고, 배치 도착률 ra/k, 배치 도착 변동 ca²/k,
    배치가 모일 때까지 기다리는 시간 (k − 1)/(2·ra) 를 더한다.
- 재진입 흐름: 그룹으로 들어오는 3개 흐름(층마다 하나)의 ca²를 평균한다. 고정점 반복으로 푼다.

시뮬레이션(8단계)으로 이 근사가 얼마나 맞는지 확인한다.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass

from params import MIN_PER_DAY, availability, route


def with_tools(params: dict, tools: dict[str, int]) -> dict:
    """대수를 바꾼 파라미터 사본."""
    p = copy.deepcopy(params)
    for g, n in tools.items():
        p["groups"][g]["tools"] = n
    return p


def with_starts(params: dict, starts: float) -> dict:
    p = copy.deepcopy(params)
    p["release"]["lots_per_day"] = starts
    return p


def kingman_ggm(ca2: float, ce2: float, u: float, m: int, te: float) -> float:
    """G/G/m 평균 대기 시간 (te와 같은 단위). u ≥ 1이면 무한대."""
    if u >= 1.0:
        return math.inf
    if u <= 0.0:
        return 0.0
    return (ca2 + ce2) / 2.0 * (u ** (math.sqrt(2.0 * (m + 1)) - 1.0)) / (m * (1.0 - u)) * te


def departure_scv(ca2: float, ce2: float, u: float, m: int) -> float:
    """linking equation: 출발 간격의 변동계수 제곱."""
    return 1.0 + (1.0 - u * u) * (ca2 - 1.0) + u * u * (ce2 - 1.0) / math.sqrt(m)


def outages(group: dict) -> list[tuple[float, float, float]]:
    """(A_k, 평균 정지 시간(분), 정지 시간 cr²) 목록."""
    out = []
    mf, mr = group["mtbf_h"], group["mttr_h"]
    out.append((mf / (mf + mr), mr * 60.0, 1.0))
    for pm in group.get("pm", []):
        frac = pm["duration_h"] / pm["interval_h"]
        out.append((1.0 - frac, pm["duration_h"] * 60.0, 0.0))
    return out


def effective_scv(group: dict, c0_2: float) -> float:
    t0 = group["process_min"]
    return c0_2 + sum((1.0 + cr2) * a * (1.0 - a) * mr / t0 for a, mr, cr2 in outages(group))


@dataclass(frozen=True)
class GroupQueue:
    group: str
    utilization: float
    ca2: float
    ce2: float
    te_min: float          # 유효 처리 시간 (배치 설비는 배치 1회)
    wait_min: float        # 방문 1회의 평균 대기 시간 (배치 형성 대기 포함)
    ct_per_visit_min: float


@dataclass(frozen=True)
class FabEstimate:
    starts_per_day: float
    groups: dict[str, GroupQueue]
    cycle_time_min: float
    raw_process_time_min: float

    @property
    def x_factor(self) -> float:
        return self.cycle_time_min / self.raw_process_time_min

    @property
    def bottleneck(self) -> GroupQueue:
        return max(self.groups.values(), key=lambda q: q.utilization)


def raw_process_time(params: dict) -> float:
    """대기 없이 경로를 한 번 지나는 시간(분). 배치 설비는 배치 1회 시간."""
    return sum(params["groups"][g]["process_min"] for g in route(params))


def estimate(params: dict, iterations: int = 50) -> FabEstimate:
    """현재 파라미터(투입량, 대수)에서 그룹별 대기와 전체 사이클 타임을 근사한다."""
    r = route(params)
    starts = params["release"]["lots_per_day"]
    lam = starts / MIN_PER_DAY  # 로트/분 (경로 1회 투입)
    c0_2 = params.get("process_time_cv", 0.0) ** 2
    groups = params["groups"]

    # 그룹별 고정 값
    fixed = {}
    for g, spec in groups.items():
        n_visits = r.count(g)
        ra = lam * n_visits  # 그룹 도착률 (로트/분)
        a = availability(spec)
        te = spec["process_min"] / a
        k = spec["batch"]["max_lots"] if "batch" in spec else 1
        u = ra / k * te / spec["tools"]
        fixed[g] = dict(ra=ra, te=te, k=k, u=u, m=spec["tools"], ce2=effective_scv(spec, c0_2))

    # 재진입 흐름의 도착 변동: 고정점 반복
    cd2 = {g: 1.0 for g in groups}
    ca2 = {}
    for _ in range(iterations):
        for g in groups:
            incoming = []
            for i, step in enumerate(r):
                if step != g:
                    continue
                incoming.append(0.0 if i == 0 else cd2[r[i - 1]])  # 첫 단계는 일정 간격 투입 (ca²=0)
            ca2[g] = sum(incoming) / len(incoming)
        new = {}
        for g, f in fixed.items():
            if f["u"] >= 1.0:
                new[g] = 1.0
                continue
            # 배치 설비: 배치 단위 변동 → 로트 단위로 되돌릴 때 k를 곱한다
            d = departure_scv(ca2[g] / f["k"], f["ce2"], f["u"], f["m"]) * f["k"]
            new[g] = d
        cd2 = new

    result = {}
    for g, f in fixed.items():
        k = f["k"]
        wait = kingman_ggm(ca2[g] / k, f["ce2"], f["u"], f["m"], f["te"])
        if k > 1:
            wait += (k - 1) / (2.0 * f["ra"])  # 배치가 모일 때까지 기다리는 시간
        result[g] = GroupQueue(
            group=g, utilization=f["u"], ca2=ca2[g], ce2=f["ce2"], te_min=f["te"],
            wait_min=wait, ct_per_visit_min=wait + f["te"],
        )
    ct = sum(result[g].ct_per_visit_min for g in r)
    return FabEstimate(starts, result, ct, raw_process_time(params))


def operating_curve(params: dict, starts_list: list[float]) -> list[FabEstimate]:
    return [estimate(with_starts(params, s)) for s in starts_list]
