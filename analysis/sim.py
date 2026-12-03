"""SimPy 기본 시뮬레이션: 재진입 흐름, 고장, PM, 배치 세정, FIFO 디스패칭.

시간 단위는 분. 설비 상태는 SEMI E10 이름으로 기록한다.

모델 규칙 (docs/FAB_MODEL.md):
- 로트는 일정 간격으로 투입되고 15단계 경로를 따른다.
- 그룹마다 대기열 하나, 설비는 FIFO로 가장 오래 기다린 로트를 가져간다.
- Clean은 배치 설비: 대기 로트가 min_lots 이상이면 max_lots까지 묶어서 처리한다. 층이 달라도 섞는다.
- 고장: 가동 시간(가공 + 대기) 기준 지수분포 간격, 지수분포 수리. 가공 중 고장이면 수리 뒤 남은 가공을 이어서 한다.
- PM: 달력 기준 주기. 진행 중인 가공을 끝낸 뒤 시작한다. PM 동안에는 고장 시계가 멈춘다.
- 처리 시간: 명목값 × U(1 − √3·cv, 1 + √3·cv) (cv=0.0289이면 ±5%).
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
    last_done: dict = field(default_factory=dict)  # 그룹 이름 → 그 그룹에서 마지막으로 끝난 시각
    finish: float | None = None


class Fab:
    def __init__(self, params: dict, cfg: SimConfig):
        self.p = params
        self.cfg = cfg
        self.env = simpy.Environment()
        self.rng = np.random.default_rng(cfg.seed)
        self.route = route(params)
        self.cv = params.get("process_time_cv", 0.0) if cfg.process_variability else 0.0
        self.qtime = {(q["from"], q["to"]): q["limit_h"] * 60.0 for q in params.get("qtime", [])}

        self.groups = {name: Group(self, name, spec) for name, spec in params["groups"].items()}
        self.lots: list[Lot] = []
        # 통계
        self.wip = 0
        self._wip_area = 0.0
        self._wip_t = 0.0
        self.step_waits: list[tuple[int, float, float]] = []   # (단계, 대기 시작, 대기 시간)
        self.qtime_checks: list[tuple[float, float, float]] = []  # (시각, 대기 시간, 한도)
        self.batch_sizes: list[tuple[float, int]] = []
        self.state_log: list[tuple] = []
        self.env.process(self._release())

    # ---- 시간 가중 WIP (warm-up 이후만) ----
    def _change_wip(self, delta: int) -> None:
        now = self.env.now
        lo = max(self._wip_t, self.cfg.warmup_min)
        if now > lo:
            self._wip_area += self.wip * (now - lo)
        self._wip_t = now
        self.wip += delta

    def _release(self):
        interval = 1440.0 / self.p["release"]["lots_per_day"]
        i = 0
        while True:
            lot = Lot(id=i, release=self.env.now)
            self.lots.append(lot)
            self._change_wip(+1)
            self.arrive(lot)
            i += 1
            yield self.env.timeout(interval)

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

    def finished(self, lot: Lot) -> None:
        lot.last_done[self.route[lot.step]] = self.env.now
        lot.step += 1
        if lot.step == len(self.route):
            lot.finish = self.env.now
            self._change_wip(-1)
        else:
            self.arrive(lot)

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
        n = spec["tools"]
        self.tools = [Tool(fab, self, f"{name}-{i + 1:02d}", i, n) for i in range(n)]

    def put(self, lot: Lot) -> None:
        self.queue.append(lot)
        old, self.signal = self.signal, self.fab.env.event()
        old.succeed()

    def take(self) -> list[Lot] | None:
        """FIFO. 배치 설비는 min_lots 이상 모였을 때 max_lots까지 가져간다."""
        if len(self.queue) < self.min_lots:
            return None
        job, self.queue = self.queue[: self.max_lots], self.queue[self.max_lots:]
        return job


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
        # PM: 같은 그룹 설비의 첫 PM을 주기 안에서 고르게 나눈다
        self.pms = []
        if cfg.pm:
            for pm in spec.get("pm", []):
                iv = pm["interval_h"] * 60.0
                self.pms.append({"name": pm["name"], "interval": iv, "duration": pm["duration_h"] * 60.0,
                                 "next": iv * (index + 0.5) / n_tools})
        self.next_fail = self._draw_fail()
        self.state = None
        self.since = 0.0
        self._last_log = None
        self.time_in = {s: 0.0 for s in E10_STATES}   # warm-up 이후 상태별 시간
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
    def _next_pm(self):
        return min(self.pms, key=lambda pm: pm["next"]) if self.pms else None

    def run(self):
        env = self.env
        while True:
            pm = self._next_pm()
            if pm is not None and pm["next"] <= env.now:
                yield from self._do_pm(pm)
                continue
            if self.next_fail <= env.now:
                yield from self._repair()
                continue
            job = self.group.take()
            if job is None:
                self.set_state(STANDBY)
                wake = min(pm["next"] if pm else math.inf, self.next_fail)
                events = [self.group.signal]
                if not math.isinf(wake):
                    events.append(env.timeout(wake - env.now))
                yield env.any_of(events)
                continue
            yield from self._process(job)

    def _process(self, job: list[Lot]):
        env = self.env
        for lot in job:
            self.fab.started(lot)
        if self.group.max_lots > 1:
            self.fab.batch_sizes.append((env.now, len(job)))
        self.set_state(PRODUCTIVE)
        remaining = self.fab.process_time(self.group.spec["process_min"])
        while remaining > 1e-9:
            to_fail = self.next_fail - env.now
            if to_fail >= remaining:
                yield env.timeout(remaining)
                remaining = 0.0
            else:
                yield env.timeout(to_fail)
                remaining -= to_fail
                yield from self._repair()
                self.set_state(PRODUCTIVE)
        for lot in job:
            self.fab.finished(lot)

    def _repair(self):
        self.set_state(UNSCHEDULED_DOWN)
        yield self.env.timeout(self.fab.rng.exponential(self.mttr) if self.mttr > 0 else 0.0)
        self.next_fail = self._draw_fail()

    def _do_pm(self, pm: dict):
        self.set_state(SCHEDULED_DOWN)
        yield self.env.timeout(pm["duration"])
        pm["next"] += pm["interval"]
        self.next_fail += pm["duration"]  # PM 동안 고장 시계 정지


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


def summarize(fab: Fab) -> RunResult:
    cfg = fab.cfg
    w0, w1 = cfg.warmup_min, cfg.end_min
    window = w1 - w0
    done = [l for l in fab.lots if l.finish is not None and w0 <= l.finish <= w1]
    th = len(done) / (window / 1440.0)
    ct = float(np.mean([l.finish - l.release for l in done])) / 60.0 if done else math.nan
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
    )


def simulate(params: dict, cfg: SimConfig) -> tuple[RunResult, Fab]:
    fab = Fab(params, cfg).run()
    return summarize(fab), fab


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
