"""SimPy 시뮬레이션: 재진입 흐름, 고장, PM, 배치 세정, 디스패칭 규칙, Q-time 투입 제어.

시간 단위는 분. 설비 상태는 SEMI E10 이름으로 기록한다.

모델 규칙 (docs/FAB_MODEL.md):
- 로트는 일정 간격으로 투입되고 15단계 경로를 따른다. 로트마다 납기(due)가 있다:
  투입 시각 + 목표 X-factor × 순수 가공 시간 (fab_params.yaml의 due_date).
- 그룹마다 대기열 하나. 설비는 디스패칭 규칙(SimConfig.dispatch_rule, 그룹별 dispatch_overrides)으로 다음 로트를 고른다.
  FIFO(기본): 대기열에 먼저 들어온 로트. EDD: 납기가 빠른 로트. CR: (납기 − 현재) ÷ 남은 순수 가공 시간이 작은 로트.
- Clean은 배치 설비: 대기 로트가 min_lots 이상이면 규칙 순서대로 max_lots까지 묶어서 처리한다. 층이 달라도 섞는다.
- Q-time 투입 제어(qtime_gating): 다음 그룹(증착) 대기열이 길어 이번 배치가 한도를 넘길 것으로 보이면 세정 시작을 늦춘다.
- 고장: 가동 시간(가공 + 대기) 기준 지수분포 간격, 지수분포 수리. 가공 중 고장이면 수리 뒤 남은 가공을 이어서 한다.
  고장 원인은 fab_params.yaml의 failure_causes 가중치로 뽑는다 (별도 난수열이라 다른 결과를 바꾸지 않는다).
- PM: 달력 기준 주기. 진행 중인 가공을 끝낸 뒤 시작한다. PM 동안에는 고장 시계가 멈춘다.
- 처리 시간: 명목값 × U(1 − √3·cv, 1 + √3·cv) (cv=0.0289이면 ±5%).
- (선택) 품질 모델(SimConfig.quality): 층마다 계측 단계에서 불량을 판정한다. 불량 로트는 재작업 횟수가 남아 있으면
  rework_share 확률로 같은 층의 식각 단계부터 다시 하고(추가 식각 → 다시 계측), 아니면 폐기한다. fab_params.yaml의 quality.
- (선택) 짧은 정지(SimConfig.minor_stops): 가공 중 몇 분 멈췄다 다시 도는 정지(경보 확인, 반송 재시도). 가공 시간에 더해지고
  E10 상태는 Productive로 남는다(실제 설비도 짧은 정지는 정지 기록 없이 가동 시간에 묻힌다). fab_params.yaml의 minor_stops.
- (선택) CONWIP 투입(SimConfig.conwip_lots): 재공을 정해진 로트 수로 유지한다(로트가 끝나거나 폐기되면 바로 새 로트 투입).
  처리 능력(최대 처리량)을 재는 실험용이다.
  이 세 가지는 각자 별도 난수열을 쓰고, 꺼져 있으면(기본) 이전 결과를 그대로 재현한다.

SimConfig의 새 손잡이는 모두 기본값에서 이전(8단계) 결과를 그대로 재현한다.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import simpy

from params import route

# SEMI E10 설비 상태 (백엔드와 공유하는 이름. 철자를 바꾸지 않는다)
PRODUCTIVE = "Productive"
STANDBY = "Standby"
ENGINEERING = "Engineering"
SCHEDULED_DOWN = "ScheduledDowntime"
UNSCHEDULED_DOWN = "UnscheduledDowntime"
NON_SCHEDULED = "NonScheduled"
E10_STATES = (PRODUCTIVE, STANDBY, ENGINEERING, SCHEDULED_DOWN, UNSCHEDULED_DOWN, NON_SCHEDULED)

STATE_LOG_FIELDS = ["tool_id", "group", "state", "start_time", "end_time", "duration_h"]
MAINTENANCE_LOG_FIELDS = ["tool_id", "group", "kind", "cause", "pm_name", "start_time", "end_time", "duration_h"]
LOT_LOG_FIELDS = ["lot_id", "step", "layer", "group", "tool_id", "release_time", "arrive_time", "start_time",
                  "end_time", "batch_id", "due_time"]
QUALITY_LOG_FIELDS = ["lot_id", "step", "layer", "tool_id", "time", "result"]
QUALITY_RESULTS = ("Pass", "Rework", "Scrap")

DISPATCH_RULES = ("FIFO", "EDD", "CR")
FAILURE = "Failure"
PREVENTIVE = "PreventiveMaintenance"
FAILURE_CAUSES = ("Mechanical", "Electrical", "Vacuum", "Process", "Transfer", "Software", "Other")
DEFAULT_DUE_XFACTOR = 1.6           # fab_params.yaml에 due_date가 없을 때
GATE_RECHECK_MIN = 10.0             # 투입 제어로 멈춘 세정 설비가 다시 확인하는 간격


@dataclass
class SimConfig:
    warmup_h: float = 30 * 24
    run_h: float = 180 * 24
    seed: int = 1
    failures: bool = True
    pm: bool = True
    process_variability: bool = True
    log_states: bool = False
    start_time: datetime = datetime(2026, 1, 1)
    # ---- 실험 손잡이 (기본값 = 8단계 동작) ----
    dispatch_rule: str = "FIFO"               # FIFO, EDD, CR
    dispatch_overrides: dict = field(default_factory=dict)  # 그룹 이름 → 규칙. 예: {"Deposition": "FIFO"}
    qtime_limit_h: float | None = None        # Q-time 한도 덮어쓰기. None이면 fab_params.yaml 값
    qtime_gating: bool = False                # 증착 대기열이 길면 세정 투입을 늦춘다
    qtime_gate_ratio: float = 1.0             # 예상 대기 > 비율 × 한도이면 세정을 멈춘다
    pm_stagger: bool = True                   # 같은 그룹 설비의 첫 PM을 주기 안에서 고르게 나눈다
    pm_offsets_h: dict = field(default_factory=dict)  # 첫 PM 시각(h). 키: "Photo-01" 또는 "Photo-01:weekly"
    clean_min_batch: int | None = None        # 배치 설비 최소 로트 수 덮어쓰기. None이면 yaml 값
    lots_per_day: float | None = None         # 하루 투입 로트 수 덮어쓰기. None이면 yaml 값
    tool_overrides: dict = field(default_factory=dict)  # 그룹 이름 → 설비 대수
    log_lots: bool = False                    # 로트 단계별 기록 (lot_log.csv)
    log_maintenance: bool = False             # 고장·PM 기록 (maintenance_log.csv)
    # ---- R3-2 손잡이 (기본값 = 꺼짐, 이전 결과 그대로) ----
    quality: bool = False                     # 계측 불량 판정 → 재작업·폐기 (fab_params.yaml의 quality)
    quality_overrides: dict = field(default_factory=dict)   # quality 값 덮어쓰기. 예: {"defect_rate_per_layer": 0.01}
    minor_stops: bool = False                 # 가공 중 짧은 정지 (fab_params.yaml의 minor_stops)
    minor_stop_scale: dict = field(default_factory=dict)    # 그룹 → 짧은 정지 확률 배율. 예: {"Photo": 0.5}
    conwip_lots: int | None = None            # CONWIP 투입: 재공을 이 로트 수로 유지. None이면 일정 간격 투입
    log_quality: bool = False                 # 계측 판정 기록 (quality_log.csv)
    # ---- A05 (기본값 = 꺼짐) ----
    # 대상 그룹의 PM 기준과 허용 창. {"groups": [...], "trigger": "calendar" | "count", "window": 0.1,
    # "spread": 0.2 (PM 시간 균등분포 ±20%, 생략하면 고정)}. 매수 기준은 yaml의 투입량에서 주기가 같아지게 환산한다
    pm_policy: dict | None = None
    # ---- A04 손잡이 (기본값 = 꺼짐). 시각은 시뮬레이션 시작부터의 시간(h) ----
    urgent_lots: int = 0                      # urgent_at_h에 정규 투입과 별도로 넣는 긴급 로트 수
    urgent_at_h: float = 0.0
    urgent_first: bool = False                # 대기열에서 긴급 로트를 먼저 가져간다
    forced_down: dict = field(default_factory=dict)         # 설비 ID → (시작, 지속). 예: {"Photo-01": (960, 24)}
    release_hold: tuple | None = None         # (시작, 끝, 분산): 정규 투입을 미뤘다가 끝난 뒤 분산 시간에 고르게 넣는다
    pm_defer: dict = field(default_factory=dict)            # 그룹 → (시작, 끝). 이 사이에 닥친 PM은 끝 시각으로 미룬다

    def __post_init__(self):
        if self.dispatch_rule not in DISPATCH_RULES:
            raise ValueError(f"dispatch_rule은 {DISPATCH_RULES} 중 하나: {self.dispatch_rule!r}")
        for g, rule in self.dispatch_overrides.items():
            if rule not in DISPATCH_RULES:
                raise ValueError(f"dispatch_overrides[{g!r}]는 {DISPATCH_RULES} 중 하나: {rule!r}")
        if self.clean_min_batch is not None and self.clean_min_batch < 1:
            raise ValueError("clean_min_batch는 1 이상")
        if self.lots_per_day is not None and self.lots_per_day <= 0:
            raise ValueError("lots_per_day는 0보다 커야 한다")
        if self.conwip_lots is not None and self.conwip_lots < 1:
            raise ValueError("conwip_lots는 1 이상")
        if self.pm_policy is not None:
            if self.pm_policy["trigger"] not in ("calendar", "count"):
                raise ValueError(f"pm_policy trigger는 calendar 또는 count: {self.pm_policy['trigger']!r}")
            if not 0.0 <= self.pm_policy["window"] < 1.0:
                raise ValueError("pm_policy window는 0 이상 1 미만")
            both = set(self.pm_policy["groups"]) & set(self.pm_defer)
            if both:       # 연기는 예정 시각만 바꿔 매수 기준·허용 창과 함께 쓰면 시간이 흐르지 않는다
                raise ValueError(f"pm_policy와 pm_defer를 같은 그룹에 함께 쓸 수 없다: {sorted(both)}")

    @property
    def end_min(self) -> float:
        return (self.warmup_h + self.run_h) * 60.0

    @property
    def warmup_min(self) -> float:
        return self.warmup_h * 60.0


@dataclass
class Lot:
    id: int
    release: float
    step: int = 0
    arrived: float = 0.0          # 현재 단계 대기열에 들어온 시각
    due: float = math.inf         # 납기 (분)
    last_done: dict = field(default_factory=dict)  # 그룹 이름 → 그 그룹에서 마지막으로 끝난 시각
    finish: float | None = None
    scrapped: bool = False        # 품질 모델에서 폐기된 로트 (finish = 폐기 시각)
    reworks: dict = field(default_factory=dict)    # 층(0부터) → 재작업 횟수
    urgent: bool = False


class Fab:
    def __init__(self, params: dict, cfg: SimConfig):
        self.p = params
        self.cfg = cfg
        self.env = simpy.Environment()
        self.rng = np.random.default_rng(cfg.seed)
        self.route = route(params)
        self.cv = params.get("process_time_cv", 0.0) if cfg.process_variability else 0.0
        self.qtime = {(q["from"], q["to"]): (cfg.qtime_limit_h if cfg.qtime_limit_h is not None else q["limit_h"]) * 60.0
                      for q in params.get("qtime", [])}
        self.lots_per_day = cfg.lots_per_day if cfg.lots_per_day is not None else params["release"]["lots_per_day"]
        self.steps_per_layer = len(params["route"]["steps_per_layer"])
        # 단계별 순수 가공 시간과 남은 순수 가공 시간 (CR 계산, 납기 계산)
        step_min = [float(params["groups"][g]["process_min"]) for g in self.route]
        self.remaining_rpt = [sum(step_min[i:]) for i in range(len(step_min))]
        self.raw_process_min = self.remaining_rpt[0]
        xf = params.get("due_date", {}).get("target_xfactor", DEFAULT_DUE_XFACTOR)
        self.due_offset = xf * self.raw_process_min
        # 고장 원인은 별도 난수열로 뽑는다 (기본 결과를 바꾸지 않도록)
        self.cause_rng = np.random.default_rng([cfg.seed, 7919])
        self.cause_weights = _cause_weights(params)
        # R3-2: 품질 모델과 짧은 정지 (각자 별도 난수열이라 꺼져 있으면 다른 결과를 바꾸지 않는다)
        self.quality = _quality_params(params, cfg) if cfg.quality else None
        self.quality_rng = np.random.default_rng([cfg.seed, 104729])
        self.minor = _minor_stop_params(params, cfg) if cfg.minor_stops else {}
        self.minor_rng = np.random.default_rng([cfg.seed, 1299709])
        self.quality_log: list[tuple] = []       # (lot, 단계 0~14, tool_id, 시각, 결과)
        self.rework_times: list[float] = []

        if cfg.pm_policy and set(cfg.pm_policy["groups"]) - set(params["groups"]):
            raise ValueError(f"pm_policy에 없는 그룹: {sorted(set(cfg.pm_policy['groups']) - set(params['groups']))}")
        self.groups = {name: Group(self, name, spec) for name, spec in params["groups"].items()}
        for (src, dst), limit in self.qtime.items():
            if src in self.groups and dst in self.groups:
                self.groups[src].gate = (self.groups[dst], limit)
        self.lots: list[Lot] = []
        # 통계
        self.wip = 0
        self._wip_area = 0.0
        self._wip_t = 0.0
        self.step_waits: list[tuple[int, float, float]] = []   # (단계, 대기 시작, 대기 시간)
        self.qtime_checks: list[tuple[float, float, float]] = []  # (시각, 대기 시간, 한도)
        self.batch_sizes: list[tuple[float, int]] = []
        self.state_log: list[tuple] = []
        self.maintenance_log: list[tuple] = []   # (tool_id, group, kind, cause, pm_name, 시작, 끝)
        self.lot_log: list[tuple] = []           # (lot, 단계 0~14, group, tool_id, 도착, 시작, 끝, batch_id)
        self._batch_seq = 0
        self.env.process(self._release())
        self.held = 0                             # 투입을 미뤄 아직 넣지 않은 로트 수
        if cfg.urgent_lots:
            self.env.process(self._urgent())

    # ---- 시간 가중 WIP (warm-up 이후만) ----
    def _change_wip(self, delta: int) -> None:
        now = self.env.now
        lo = max(self._wip_t, self.cfg.warmup_min)
        if now > lo:
            self._wip_area += self.wip * (now - lo)
        self._wip_t = now
        self.wip += delta

    def _new_lot(self, planned: float | None = None, urgent: bool = False) -> None:
        # 납기는 예정 투입 시각 기준이다 (투입을 미뤄도 납기는 밀리지 않는다)
        due = (self.env.now if planned is None else planned) + self.due_offset
        lot = Lot(id=len(self.lots), release=self.env.now, due=due, urgent=urgent)
        self.lots.append(lot)
        self._change_wip(+1)
        self.arrive(lot)

    def _release(self):
        interval = 1440.0 / self.lots_per_day
        i = 0
        while True:
            if self.cfg.conwip_lots is not None and i >= self.cfg.conwip_lots:
                return      # CONWIP: 처음 N로트만 일정 간격으로 넣고, 그 뒤로는 로트가 나갈 때마다 넣는다
            hold = self.cfg.release_hold
            if hold and hold[0] * 60.0 <= self.env.now < hold[1] * 60.0:
                self.env.process(self._late_release(self.env.now, interval))
            else:
                self._new_lot()
            i += 1
            yield self.env.timeout(interval)

    def _late_release(self, planned: float, interval: float):
        """보류한 로트 1개를 [끝, 끝+분산)의 같은 상대 위치에 넣는다."""
        start, end, spread = (h * 60.0 for h in self.cfg.release_hold)
        self.held += 1
        yield self.env.timeout(end + (planned - start) / (end - start) * spread - self.env.now)
        self.held -= 1
        self._new_lot(planned)

    def _urgent(self):
        yield self.env.timeout(self.cfg.urgent_at_h * 60.0)
        for _ in range(self.cfg.urgent_lots):
            self._new_lot(urgent=True)

    def _leave(self, lot: Lot) -> None:
        lot.finish = self.env.now
        self._change_wip(-1)
        if self.cfg.conwip_lots is not None:
            self._new_lot()

    def arrive(self, lot: Lot) -> None:
        lot.arrived = self.env.now
        self.groups[self.route[lot.step]].put(lot)

    def started(self, lot: Lot) -> None:
        now = self.env.now
        self.step_waits.append((lot.step, lot.arrived, now - lot.arrived))
        group = self.route[lot.step]
        if lot.step > 0:
            prev = self.route[lot.step - 1]
            limit = self.qtime.get((prev, group))
            if limit is not None:
                self.qtime_checks.append((now, now - lot.last_done[prev], limit))

    def finished(self, lot: Lot, tool_id: str = "") -> None:
        lot.last_done[self.route[lot.step]] = self.env.now
        if self.quality is not None and self.route[lot.step] == self.quality["inspect_group"]:
            result = self._inspect(lot)
            if self.cfg.log_quality:
                self.quality_log.append((lot, lot.step, tool_id, self.env.now, result))
            if result == "Scrap":
                lot.scrapped = True
                self._leave(lot)
                return
            if result == "Rework":
                lot.step = self._rework_step(lot.step)
                self.arrive(lot)
                return
        lot.step += 1
        if lot.step == len(self.route):
            self._leave(lot)
        else:
            self.arrive(lot)

    def _inspect(self, lot: Lot) -> str:
        """계측 판정. 불량이면 재작업 횟수가 남았을 때 rework_share 확률로 재작업, 아니면 폐기."""
        q = self.quality
        layer = lot.step // self.steps_per_layer
        rates = q["defect_rate_per_layer"]
        p = rates[layer] if isinstance(rates, (list, tuple)) else rates
        if self.quality_rng.random() >= p:
            return "Pass"
        u = self.quality_rng.random()
        if lot.reworks.get(layer, 0) < q["max_rework"] and u < q["rework_share"]:
            lot.reworks[layer] = lot.reworks.get(layer, 0) + 1
            self.rework_times.append(self.env.now)
            return "Rework"
        return "Scrap"

    def _rework_step(self, step: int) -> int:
        """재작업으로 돌아갈 단계: 같은 층의 rework_group 단계 (계측 앞)."""
        layer_start = step - step % self.steps_per_layer
        for i in range(layer_start, step):
            if self.route[i] == self.quality["rework_group"]:
                return i
        raise ValueError(f"{self.quality['rework_group']} 단계가 같은 층의 계측 앞에 없다")

    def reworks_in_window(self) -> int:
        return sum(1 for t in self.rework_times if self.cfg.warmup_min <= t <= self.cfg.end_min)

    def minor_stop(self, group: str) -> float:
        """이번 가공에 더해질 짧은 정지 시간(분). 꺼져 있으면 0."""
        spec = self.minor.get(group)
        if not spec or spec["prob_per_lot"] <= 0:
            return 0.0
        if self.minor_rng.random() >= spec["prob_per_lot"]:
            return 0.0
        return float(self.minor_rng.exponential(spec["mean_min"]))

    def priority(self, lot: Lot, rule: str | None = None) -> float:
        """작을수록 먼저. EDD: 납기. CR: (납기 − 현재) ÷ 남은 순수 가공 시간."""
        rule = rule or self.cfg.dispatch_rule
        if rule == "EDD":
            return lot.due
        if rule == "CR":
            return (lot.due - self.env.now) / self.remaining_rpt[lot.step]
        raise ValueError(rule)

    def sample_cause(self, group: str) -> str:
        causes, cum = self.cause_weights.get(group, self.cause_weights["default"])
        return causes[min(int(np.searchsorted(cum, self.cause_rng.random(), side="right")), len(causes) - 1)]

    def process_time(self, nominal: float) -> float:
        if self.cv <= 0:
            return nominal
        half = math.sqrt(3.0) * self.cv
        return nominal * self.rng.uniform(1.0 - half, 1.0 + half)

    def run(self) -> "Fab":
        self.env.run(until=self.cfg.end_min)
        self._change_wip(0)
        for g in self.groups.values():
            for t in g.tools:
                t.close()
        return self


class Group:
    def __init__(self, fab: Fab, name: str, spec: dict):
        self.fab = fab
        self.name = name
        self.spec = spec
        self.queue: list[Lot] = []
        self.signal = fab.env.event()
        batch = spec.get("batch")
        self.max_lots = batch["max_lots"] if batch else 1
        self.min_lots = batch["min_lots"] if batch else 1
        if batch and fab.cfg.clean_min_batch is not None:
            if fab.cfg.clean_min_batch > self.max_lots:
                raise ValueError(f"clean_min_batch({fab.cfg.clean_min_batch})가 max_lots({self.max_lots})보다 크다")
            self.min_lots = fab.cfg.clean_min_batch
        self.rule = fab.cfg.dispatch_overrides.get(name, fab.cfg.dispatch_rule)
        self.in_process = 0                     # 이 그룹 설비가 지금 가공 중인 로트 수
        self.gate: tuple[Group, float] | None = None   # (Q-time 다음 그룹, 한도 분)
        n = fab.cfg.tool_overrides.get(name, spec["tools"])
        if n < 1:
            raise ValueError(f"{name} 설비 대수는 1 이상")
        self.tools = [Tool(fab, self, f"{name}-{i + 1:02d}", i, n) for i in range(n)]

    def put(self, lot: Lot) -> None:
        self.queue.append(lot)
        old, self.signal = self.signal, self.fab.env.event()
        old.succeed()

    def take(self) -> list[Lot] | None:
        """디스패칭 규칙 순서로 가져간다. 배치 설비는 min_lots 이상 모였을 때 max_lots까지 가져간다.

        FIFO는 대기열 도착 순서. EDD·CR은 우선순위가 같으면 도착 순서.
        """
        if len(self.queue) < self.min_lots:
            return None
        urgent = self.fab.cfg.urgent_first
        if self.rule == "FIFO" and not urgent:
            job, self.queue = self.queue[: self.max_lots], self.queue[self.max_lots:]
            return job
        key, rule = self.fab.priority, self.rule
        order = sorted(range(len(self.queue)),
                       key=lambda i: (urgent and not self.queue[i].urgent,
                                      0 if rule == "FIFO" else key(self.queue[i], rule), i))[: self.max_lots]
        chosen = set(order)
        job = [self.queue[i] for i in order]
        self.queue = [lot for i, lot in enumerate(self.queue) if i not in chosen]
        return job

    def gate_closed(self) -> bool:
        """Q-time 투입 제어: 지금 배치를 시작하면 다음 그룹에서 한도를 넘길 것으로 보이면 True.

        예상 대기 = (다음 그룹 대기 + 이 그룹 가공 중 + 이번 배치 로트 수) × 다음 그룹 처리 시간 ÷ 가동 가능 대수
                    − 이 그룹 처리 시간 (가공하는 동안 다음 그룹도 일한다)
        """
        if self.gate is None or not self.fab.cfg.qtime_gating:
            return False
        nxt, limit = self.gate
        up = sum(1 for t in nxt.tools if t.state in (PRODUCTIVE, STANDBY))
        if up == 0:
            return True
        k = min(len(self.queue), self.max_lots)
        ahead = len(nxt.queue) + self.in_process + k
        est = ahead * nxt.spec["process_min"] / up - self.spec["process_min"]
        return est > self.fab.cfg.qtime_gate_ratio * limit


class Tool:
    def __init__(self, fab: Fab, group: Group, tool_id: str, index: int, n_tools: int):
        self.fab = fab
        self.env = fab.env
        self.group = group
        self.id = tool_id
        spec = group.spec
        cfg = fab.cfg
        self.mtbf = spec["mtbf_h"] * 60.0 if cfg.failures and spec.get("mtbf_h") else math.inf
        self.mttr = spec["mttr_h"] * 60.0 if cfg.failures and spec.get("mttr_h") else 0.0
        # PM: 같은 그룹 설비의 첫 PM을 주기 안에서 고르게 나눈다 (pm_stagger=False면 모두 주기의 절반에)
        # pm_offsets_h가 있으면 그 시각(h)에 첫 PM을 한다. "도구:PM이름" 키가 "도구" 키보다 우선
        self.pms = []
        if cfg.pm:
            for pm in spec.get("pm", []):
                iv = pm["interval_h"] * 60.0
                first = iv * (index + 0.5) / n_tools if cfg.pm_stagger else iv * 0.5
                off = cfg.pm_offsets_h.get(f"{tool_id}:{pm['name']}", cfg.pm_offsets_h.get(tool_id))
                if off is not None:
                    if off < 0:
                        raise ValueError(f"pm_offsets_h는 0 이상: {tool_id} {off}")
                    first = off * 60.0
                self.pms.append({"name": pm["name"], "interval": iv, "duration": pm["duration_h"] * 60.0,
                                 "next": first})
        pol = cfg.pm_policy
        self.policy = pol if pol and group.name in pol["groups"] else None
        if self.policy:
            # 매수(로트) 기준: 기준 투입량에서 PM 주기 동안 설비 1대가 처리하는 양. 첫 PM은 달력과 똑같이 엇갈린다
            per_min = fab.p["release"]["lots_per_day"] * fab.p["route"]["layers"] / n_tools / 1440.0
            for pm in self.pms:
                pm["limit"] = pm["interval"] * per_min
                pm["used"] = pm["limit"] * (1.0 - pm["next"] / pm["interval"])
            self.pm_rng = np.random.default_rng([cfg.seed, 32452843, list(fab.p["groups"]).index(group.name), index])
        self.next_fail = self._draw_fail()
        forced = cfg.forced_down.get(tool_id)
        self.forced = (forced[0] * 60.0, forced[1] * 60.0) if forced else None
        self.defer = cfg.pm_defer.get(group.name)
        self.state = None
        self.since = 0.0
        self._last_log = None
        self.time_in = {s: 0.0 for s in E10_STATES}   # warm-up 이후 상태별 시간
        self.minor_stop_min = 0.0                      # warm-up 이후 시작한 가공의 짧은 정지 합 (검증용)
        self.set_state(STANDBY)
        self.env.process(self.run())

    def _draw_fail(self) -> float:
        if math.isinf(self.mtbf):
            return math.inf
        return self.env.now + self.fab.rng.exponential(self.mtbf)

    # ---- 상태 기록 ----
    def _account(self, until: float) -> None:
        lo = max(self.since, self.fab.cfg.warmup_min)
        hi = min(until, self.fab.cfg.end_min)
        if hi > lo:
            self.time_in[self.state] += hi - lo
        if self.fab.cfg.log_states and until > self.since:
            log = self.fab.state_log
            last = self._last_log
            if last is not None and log[last][2] == self.state and log[last][4] == self.since:
                # 길이 0인 다른 상태를 사이에 두고 같은 상태가 이어지면 한 구간으로 합친다
                log[last] = log[last][:4] + (until,)
            else:
                self._last_log = len(log)
                log.append((self.id, self.group.name, self.state, self.since, until))

    def set_state(self, state: str) -> None:
        assert state in E10_STATES
        if state == self.state:
            return
        if self.state is not None:
            self._account(self.env.now)
        self.state = state
        self.since = self.env.now

    def close(self) -> None:
        self._account(self.env.now)
        self.since = self.env.now

    # ---- 동작 ----
    def _next_down(self) -> float:
        """다음 고장 시각: 난수 고장과 지정 고장 중 이른 것."""
        return min(self.next_fail, self.forced[0]) if self.forced else self.next_fail

    def _next_pm(self):
        return min(self.pms, key=lambda pm: pm["next"]) if self.pms else None

    def _due_pm(self):
        """지금 할 PM과, 없으면 다시 확인할 시각. 허용 창: 하한을 넘고 대기열이 비면 하고, 상한을 넘으면 강제."""
        now = self.env.now
        if not self.policy:
            pm = self._next_pm()
            if pm is None:
                return None, math.inf
            return (pm, now) if pm["next"] <= now else (None, pm["next"])
        w, idle = self.policy["window"], not self.group.queue
        if self.policy["trigger"] == "count":      # 대기 중에는 매수가 늘지 않으므로 깨울 시각이 없다
            ready = [pm for pm in self.pms if pm["used"] >= pm["limit"] * (1 - w if idle else 1 + w) - 1e-9]
            return (max(ready, key=lambda pm: pm["used"] / pm["limit"]) if ready else None), math.inf
        edges = [(pm["next"] - w * pm["interval"], pm["next"] + w * pm["interval"], pm) for pm in self.pms]
        ready = [pm for lo, hi, pm in edges if now >= (lo if idle else hi)]
        if ready:
            return min(ready, key=lambda pm: pm["next"]), now
        return None, min((lo if lo > now else hi for lo, hi, _ in edges), default=math.inf)

    def run(self):
        env = self.env
        while True:
            pm, pm_wake = self._due_pm()
            if pm is not None:
                if self.defer and self.defer[0] * 60.0 <= env.now < self.defer[1] * 60.0:
                    pm["next"] = self.defer[1] * 60.0
                    continue
                yield from self._do_pm(pm)
                continue
            if self._next_down() <= env.now:
                yield from self._repair()
                continue
            gated = len(self.group.queue) >= self.group.min_lots and self.group.gate_closed()
            job = None if gated else self.group.take()
            if job is None:
                self.set_state(STANDBY)
                wake = min(pm_wake, self._next_down())
                if gated:
                    wake = min(wake, env.now + GATE_RECHECK_MIN)
                events = [self.group.signal]
                if not math.isinf(wake):
                    events.append(env.timeout(wake - env.now))
                yield env.any_of(events)
                continue
            yield from self._process(job)

    def _process(self, job: list[Lot]):
        env = self.env
        start = env.now
        for lot in job:
            self.fab.started(lot)
        batch_id = ""
        if self.group.max_lots > 1:
            self.fab.batch_sizes.append((env.now, len(job)))
            self.fab._batch_seq += 1
            batch_id = f"B{self.fab._batch_seq:06d}"
        self.group.in_process += len(job)
        self.set_state(PRODUCTIVE)
        remaining = self.fab.process_time(self.group.spec["process_min"])
        if self.fab.minor:
            stop = self.fab.minor_stop(self.group.name)
            remaining += stop
            if stop > 0 and env.now >= self.fab.cfg.warmup_min:
                self.minor_stop_min += stop
        while remaining > 1e-9:
            # 난수 고장을 고치는 동안 지정 고장 시각이 지났으면 바로 이어서 처리한다
            to_fail = max(0.0, self._next_down() - env.now)
            if to_fail >= remaining:
                yield env.timeout(remaining)
                remaining = 0.0
            else:
                yield env.timeout(to_fail)
                remaining -= to_fail
                yield from self._repair()
                self.set_state(PRODUCTIVE)
        self.group.in_process -= len(job)
        if self.policy:
            for p in self.pms:
                p["used"] += len(job)
        if self.fab.cfg.log_lots:
            for lot in job:
                self.fab.lot_log.append((lot, lot.step, self.group.name, self.id, lot.arrived, start, env.now,
                                         batch_id))
        for lot in job:
            self.fab.finished(lot, self.id)

    def _repair(self):
        self.set_state(UNSCHEDULED_DOWN)
        t0 = self.env.now
        if self.forced and self.forced[0] <= t0:
            # 지정 고장: 난수를 쓰지 않고, 그동안 난수 고장 시계를 멈춘다
            duration, self.forced = self.forced[1], None
            yield self.env.timeout(duration)
            self.next_fail += duration
            if self.fab.cfg.log_maintenance:
                self.fab.maintenance_log.append((self.id, self.group.name, FAILURE, "Other", "", t0, self.env.now))
            return
        cause = self.fab.sample_cause(self.group.name)
        yield self.env.timeout(self.fab.rng.exponential(self.mttr) if self.mttr > 0 else 0.0)
        self.next_fail = self._draw_fail()
        if self.fab.cfg.log_maintenance and self.env.now > t0:
            self.fab.maintenance_log.append((self.id, self.group.name, FAILURE, cause, "", t0, self.env.now))

    def _do_pm(self, pm: dict):
        self.set_state(SCHEDULED_DOWN)
        t0 = self.env.now
        duration = pm["duration"]
        if self.policy:
            spread = self.policy.get("spread", 0.0)
            if spread:
                duration *= self.pm_rng.uniform(1 - spread, 1 + spread)
        yield self.env.timeout(duration)
        pm["next"] += pm["interval"]
        if self.policy:
            pm["used"] = 0.0
        self.next_fail += duration  # PM 동안 고장 시계 정지
        if self.fab.cfg.log_maintenance:
            self.fab.maintenance_log.append((self.id, self.group.name, PREVENTIVE, "", pm["name"], t0, self.env.now))


# ---- 결과 집계 ----

@dataclass
class RunResult:
    seed: int
    throughput_per_day: float
    cycle_time_h: float
    wip: float
    littles_wip: float                     # TH × CT
    utilization: dict[str, float]          # Productive / (Productive + Standby)  (= 가용 시간 대비)
    availability: dict[str, float]         # (Productive + Standby) / 전체 시간
    state_fraction: dict[str, dict[str, float]]
    mean_wait_h_by_group: dict[str, float]
    mean_batch_size: float
    qtime_checks: int
    qtime_violations: int
    lots_completed: int
    on_time_rate: float = math.nan          # 측정 구간에 끝난 로트 중 납기 안에 끝난 비율
    mean_tardiness_h: float = math.nan      # 평균 납기 지연 (늦지 않은 로트는 0)
    cycle_time_std_h: float = math.nan      # 로트별 사이클 타임 표준편차
    lots_scrapped: int = 0                  # 측정 구간에 폐기된 로트 (품질 모델)
    reworks: int = 0                        # 측정 구간의 재작업 판정 수 (품질 모델)

    @property
    def qtime_violation_rate(self) -> float:
        return self.qtime_violations / self.qtime_checks if self.qtime_checks else 0.0


def summarize(fab: Fab) -> RunResult:
    cfg = fab.cfg
    w0, w1 = cfg.warmup_min, cfg.end_min
    window = w1 - w0
    left = [l for l in fab.lots if l.finish is not None and w0 <= l.finish <= w1]
    done = [l for l in left if not l.scrapped]     # 처리량·사이클 타임은 정상 완료 로트만
    th = len(done) / (window / 1440.0)
    ct = float(np.mean([l.finish - l.release for l in done])) / 60.0 if done else math.nan
    ct_std = float(np.std([l.finish - l.release for l in done], ddof=1)) / 60.0 if len(done) > 1 else math.nan
    late = [max(0.0, l.finish - l.due) for l in done]
    on_time = sum(1 for x in late if x <= 0) / len(done) if done else math.nan
    tardy = float(np.mean(late)) / 60.0 if done else math.nan
    wip = fab._wip_area / window

    util, avail, frac = {}, {}, {}
    for name, g in fab.groups.items():
        tot = {s: sum(t.time_in[s] for t in g.tools) for s in E10_STATES}
        cal = window * len(g.tools)
        up = tot[PRODUCTIVE] + tot[STANDBY]
        util[name] = tot[PRODUCTIVE] / up if up > 0 else math.nan
        avail[name] = up / cal
        frac[name] = {s: tot[s] / cal for s in E10_STATES}

    waits: dict[str, list[float]] = {g: [] for g in fab.groups}
    for step, t_arr, w in fab.step_waits:
        if t_arr >= w0:
            waits[fab.route[step]].append(w)
    mean_wait = {g: (float(np.mean(v)) / 60.0 if v else math.nan) for g, v in waits.items()}
    bs = [k for t, k in fab.batch_sizes if t >= w0]
    qc = [(w, lim) for t, w, lim in fab.qtime_checks if t >= w0]
    return RunResult(
        seed=cfg.seed, throughput_per_day=th, cycle_time_h=ct, wip=wip,
        littles_wip=th / 24.0 * ct, utilization=util, availability=avail, state_fraction=frac,
        mean_wait_h_by_group=mean_wait, mean_batch_size=float(np.mean(bs)) if bs else math.nan,
        qtime_checks=len(qc), qtime_violations=sum(1 for w, lim in qc if w > lim), lots_completed=len(done),
        on_time_rate=on_time, mean_tardiness_h=tardy, cycle_time_std_h=ct_std,
        lots_scrapped=len(left) - len(done), reworks=fab.reworks_in_window(),
    )


def simulate(params: dict, cfg: SimConfig) -> tuple[RunResult, Fab]:
    fab = Fab(params, cfg).run()
    return summarize(fab), fab


def _cause_weights(params: dict) -> dict[str, tuple[list[str], np.ndarray]]:
    """fab_params.yaml의 failure_causes → 그룹별 (원인 목록, 누적 확률). 그룹 항목이 없으면 default."""
    table = params.get("failure_causes") or {"default": {"Other": 1.0}}
    out = {}
    for key, weights in table.items():
        unknown = set(weights) - set(FAILURE_CAUSES)
        if unknown:
            raise ValueError(f"알 수 없는 고장 원인 {unknown} ({key})")
        causes = [c for c in FAILURE_CAUSES if weights.get(c, 0) > 0]
        w = np.array([weights[c] for c in causes], dtype=float)
        out[key] = (causes, np.cumsum(w / w.sum()))
    if "default" not in out:
        raise ValueError("failure_causes에 default가 필요하다")
    return out


QUALITY_DEFAULTS = {"inspect_group": "Metrology", "rework_group": "Etch", "defect_rate_per_layer": 0.0,
                    "rework_share": 0.0, "max_rework": 1}


def _quality_params(params: dict, cfg: SimConfig) -> dict:
    """fab_params.yaml의 quality + SimConfig.quality_overrides. 확률은 0~1."""
    q = dict(QUALITY_DEFAULTS)
    q.update(params.get("quality") or {})
    q.update(cfg.quality_overrides)
    rates = q["defect_rate_per_layer"]
    for r in (rates if isinstance(rates, (list, tuple)) else [rates]):
        if not 0.0 <= r <= 1.0:
            raise ValueError(f"defect_rate_per_layer는 0~1: {r}")
    if isinstance(rates, (list, tuple)) and len(rates) != params["route"]["layers"]:
        raise ValueError("defect_rate_per_layer 목록 길이는 층 수와 같아야 한다")
    if not 0.0 <= q["rework_share"] <= 1.0:
        raise ValueError(f"rework_share는 0~1: {q['rework_share']}")
    if q["max_rework"] < 0:
        raise ValueError("max_rework는 0 이상")
    steps = params["route"]["steps_per_layer"]
    if q["inspect_group"] not in steps or q["rework_group"] not in steps:
        raise ValueError("inspect_group, rework_group은 공정 경로의 그룹이어야 한다")
    return q


def _minor_stop_params(params: dict, cfg: SimConfig) -> dict[str, dict]:
    """그룹별 짧은 정지 {prob_per_lot, mean_min}. 그룹 항목이 없으면 default. minor_stop_scale로 확률을 곱한다."""
    table = params.get("minor_stops") or {}
    default = table.get("default", {"prob_per_lot": 0.0, "mean_min": 0.0})
    out = {}
    for g in params["groups"]:
        spec = dict(default)
        spec.update(table.get(g, {}))
        spec["prob_per_lot"] = min(1.0, spec["prob_per_lot"] * cfg.minor_stop_scale.get(g, 1.0))
        if spec["prob_per_lot"] < 0 or spec["mean_min"] < 0:
            raise ValueError(f"minor_stops 값은 0 이상: {g}")
        out[g] = spec
    return out


def _iso(fab: Fab, minutes: float) -> str:
    return (fab.cfg.start_time + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def lot_id(lot: Lot) -> str:
    return f"L{lot.id:05d}"


def write_state_log(fab: Fab, path: str | Path, from_h: float = 0.0, until_h: float | None = None) -> int:
    """E10 상태 구간을 CSV로 쓴다. [from_h, until_h) (시뮬레이션 시작 기준 시간) 구간으로 잘라 쓴다."""
    start = fab.cfg.start_time
    lo = from_h * 60.0
    hi = math.inf if until_h is None else until_h * 60.0
    rows = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(STATE_LOG_FIELDS)
        for tool_id, group, state, t0, t1 in sorted(fab.state_log, key=lambda r: (r[3], r[0])):
            a, b = max(t0, lo), min(t1, hi)
            if b <= a:
                continue
            w.writerow([tool_id, group, state,
                        (start + timedelta(minutes=a)).isoformat(timespec="seconds"),
                        (start + timedelta(minutes=b)).isoformat(timespec="seconds"),
                        f"{(b - a) / 60.0:.6f}"])
            rows += 1
    return rows


def mean_ci(values: list[float], confidence: float = 0.95) -> tuple[float, float]:
    """평균과 신뢰구간 반폭 (t 분포)."""
    from scipy import stats

    x = np.asarray(values, dtype=float)
    if len(x) < 2:
        return float(x.mean()), math.nan
    half = stats.t.ppf(0.5 + confidence / 2.0, len(x) - 1) * x.std(ddof=1) / math.sqrt(len(x))
    return float(x.mean()), float(half)


def write_maintenance_log(fab: Fab, path: str | Path, from_h: float = 0.0, until_h: float | None = None) -> int:
    """고장·PM 기록을 CSV로 쓴다 (SimConfig.log_maintenance=True 필요).

    시작 시각이 [from_h, until_h) 안인 기록만, 자르지 않고 쓴다. 시뮬레이션이 끝날 때 진행 중이던 고장·PM은 기록하지 않는다.
    """
    if not fab.cfg.log_maintenance:
        raise ValueError("SimConfig(log_maintenance=True)로 실행해야 한다")
    lo = from_h * 60.0
    hi = math.inf if until_h is None else until_h * 60.0
    rows = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(MAINTENANCE_LOG_FIELDS)
        for tool_id, group, kind, cause, pm_name, t0, t1 in sorted(fab.maintenance_log, key=lambda r: (r[5], r[0])):
            if not lo <= t0 < hi:
                continue
            w.writerow([tool_id, group, kind, cause, pm_name, _iso(fab, t0), _iso(fab, t1), f"{(t1 - t0) / 60.0:.6f}"])
            rows += 1
    return rows


def write_lot_log(fab: Fab, path: str | Path, from_h: float = 0.0, until_h: float | None = None) -> int:
    """로트가 단계를 하나 마칠 때마다 한 줄 (SimConfig.log_lots=True 필요).

    가공 시작 시각이 [from_h, until_h) 안인 줄만 쓴다. step은 1~15, layer는 1~3, batch_id는 배치 설비(세정)만.
    """
    if not fab.cfg.log_lots:
        raise ValueError("SimConfig(log_lots=True)로 실행해야 한다")
    lo = from_h * 60.0
    hi = math.inf if until_h is None else until_h * 60.0
    spl = fab.steps_per_layer
    rows = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(LOT_LOG_FIELDS)
        for lot, step, group, tool_id, t_arr, t0, t1, batch_id in sorted(
                fab.lot_log, key=lambda r: (r[5], r[0].id)):
            if not lo <= t0 < hi:
                continue
            w.writerow([lot_id(lot), step + 1, step // spl + 1, group, tool_id, _iso(fab, lot.release),
                        _iso(fab, t_arr), _iso(fab, t0), _iso(fab, t1), batch_id, _iso(fab, lot.due)])
            rows += 1
    return rows


def write_logs(fab: Fab, out_dir: str | Path, from_h: float = 0.0, until_h: float | None = None,
               suffix: str = "") -> dict[str, int]:
    """켜져 있는 로그를 모두 out_dir에 쓴다: e10_state_log, maintenance_log, lot_log (+suffix).csv. 파일별 행 수를 돌려준다."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    n = {}
    if fab.cfg.log_states:
        n["e10_state_log"] = write_state_log(fab, out / f"e10_state_log{suffix}.csv", from_h, until_h)
    if fab.cfg.log_maintenance:
        n["maintenance_log"] = write_maintenance_log(fab, out / f"maintenance_log{suffix}.csv", from_h, until_h)
    if fab.cfg.log_lots:
        n["lot_log"] = write_lot_log(fab, out / f"lot_log{suffix}.csv", from_h, until_h)
    if fab.cfg.log_quality:
        n["quality_log"] = write_quality_log(fab, out / f"quality_log{suffix}.csv", from_h, until_h)
    return n


def write_quality_log(fab: Fab, path: str | Path, from_h: float = 0.0, until_h: float | None = None) -> int:
    """계측 판정마다 한 줄 (SimConfig(quality=True, log_quality=True) 필요). result는 Pass, Rework, Scrap.

    판정 시각이 [from_h, until_h) 안인 줄만 쓴다. step은 계측 단계 번호(1~15), layer는 1~3.
    재작업한 로트는 lot_log.csv에 같은 (lot_id, step) 줄이 두 번 나온다 (식각·계측을 다시 하므로).
    """
    if not fab.cfg.log_quality:
        raise ValueError("SimConfig(log_quality=True)로 실행해야 한다")
    lo = from_h * 60.0
    hi = math.inf if until_h is None else until_h * 60.0
    spl = fab.steps_per_layer
    rows = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(QUALITY_LOG_FIELDS)
        for lot, step, tool_id, t, result in sorted(fab.quality_log, key=lambda r: (r[3], r[0].id)):
            if not lo <= t < hi:
                continue
            w.writerow([lot_id(lot), step + 1, step // spl + 1, tool_id, _iso(fab, t), result])
            rows += 1
    return rows
