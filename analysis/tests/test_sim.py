"""SimPy 시뮬레이션을 손으로 답을 알 수 있는 작은 경우로 확인한다."""
import copy
import csv
import math

import pytest

from capacity import utilization
from params import load_params
from sim import (E10_STATES, STATE_LOG_FIELDS, SimConfig, mean_ci, simulate, write_state_log)

BASE = load_params()
NO_RANDOM = dict(failures=False, pm=False, process_variability=False)


def params(**release):
    p = copy.deepcopy(BASE)
    p["release"].update(release)
    return p


def test_single_lot_cycle_time_equals_raw_process_time():
    # 하루 1로트, 고장·PM·변동 없음, 배치 최소 1로트 → 대기 0, CT = 3 × (90+60+65+75+20) = 930분
    p = params(lots_per_day=1)
    p["groups"]["Clean"]["batch"]["min_lots"] = 1
    r, fab = simulate(p, SimConfig(warmup_h=0, run_h=240, **NO_RANDOM))
    assert r.lots_completed == 10
    assert r.cycle_time_h == pytest.approx(15.5)
    assert all(w == pytest.approx(0.0) for _, _, w in fab.step_waits)
    assert r.qtime_violations == 0
    # Little's Law: 10로트 × 15.5h / 240h = 0.6458
    assert r.wip == pytest.approx(155 / 240)
    assert r.littles_wip == pytest.approx(r.wip)


def test_deterministic_utilization_matches_hand_calc():
    # 고장·PM이 없으면 가용률 1 → Photo 가동률 = 22 × 3 × 65 / (4 × 1,440) = 0.7448
    r, _ = simulate(BASE, SimConfig(warmup_h=2 * 24, run_h=5 * 24, **NO_RANDOM))
    no_down = copy.deepcopy(BASE)
    for g in no_down["groups"].values():
        g["pm"], g["mttr_h"] = [], 0.0
    for g in ["Deposition", "Photo", "Etch", "Metrology"]:
        assert r.utilization[g] == pytest.approx(utilization(no_down, g, 22), abs=0.01), g
    assert r.utilization["Photo"] == pytest.approx(4290 / 5760, abs=0.01)
    assert r.throughput_per_day == pytest.approx(22, abs=0.5)


def test_batch_starts_at_min_lots_and_fills_to_max():
    # 15분마다 1로트, Clean 1대: 30분에 3로트가 모여 첫 배치(3로트), 90분 뒤(120분)에 대기 6로트 중 4로트
    p = params(lots_per_day=96)
    p["groups"]["Clean"]["tools"] = 1
    _, fab = simulate(p, SimConfig(warmup_h=0, run_h=3, **NO_RANDOM))
    assert fab.batch_sizes[0] == (pytest.approx(30.0), 3)
    assert fab.batch_sizes[1] == (pytest.approx(120.0), 4)


def test_pm_time_fraction_exact_without_failures():
    # 그룹마다 24시간마다 2시간 PM 하나 → 계획 정지 비율 2/24
    p = params(lots_per_day=1)
    for g in p["groups"].values():
        g["pm"] = [{"name": "daily", "interval_h": 24, "duration_h": 2}]
    r, _ = simulate(p, SimConfig(warmup_h=0, run_h=240, failures=False, pm=True, process_variability=False))
    for g in p["groups"]:
        assert r.state_fraction[g]["ScheduledDowntime"] == pytest.approx(2 / 24, abs=1e-9), g
        assert r.availability[g] == pytest.approx(22 / 24, abs=1e-9)


def test_states_are_e10_and_cover_all_time():
    r, _ = simulate(BASE, SimConfig(warmup_h=24, run_h=10 * 24, seed=3))
    for g, frac in r.state_fraction.items():
        assert set(frac) == set(E10_STATES)
        assert sum(frac.values()) == pytest.approx(1.0, abs=1e-9), g
        assert frac["Engineering"] == 0 and frac["NonScheduled"] == 0


def test_littles_law_with_failures_and_pm():
    r, _ = simulate(BASE, SimConfig(warmup_h=10 * 24, run_h=30 * 24, seed=5))
    assert r.littles_wip == pytest.approx(r.wip, rel=0.05)


def test_qtime_violation_when_deposition_is_overloaded():
    # Deposition 1대로 하루 66번 방문 × 60분 > 1,440분 → 대기가 계속 늘어 Q-time 4시간을 넘는다
    p = params(lots_per_day=22)
    p["groups"]["Deposition"]["tools"] = 1
    r, _ = simulate(p, SimConfig(warmup_h=0, run_h=3 * 24, **NO_RANDOM))
    assert r.qtime_violations > 0


def test_state_log_csv_contract(tmp_path):
    _, fab = simulate(BASE, SimConfig(warmup_h=0, run_h=3 * 24, seed=7, log_states=True))
    path = tmp_path / "states.csv"
    n = write_state_log(fab, path)
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0].keys()) == STATE_LOG_FIELDS
    assert len(rows) == n > 0
    assert {r["state"] for r in rows} <= set(E10_STATES)
    assert all(float(r["duration_h"]) >= 0 for r in rows)
    # 설비마다 구간이 빈틈 없이 이어진다
    by_tool = {}
    for r in rows:
        by_tool.setdefault(r["tool_id"], []).append(r)
    assert len(by_tool) == sum(g["tools"] for g in BASE["groups"].values())
    for tool_rows in by_tool.values():
        for a, b in zip(tool_rows, tool_rows[1:]):
            assert a["end_time"] == b["start_time"]
            assert a["state"] != b["state"]


def test_mean_ci_t_distribution():
    m, h = mean_ci([1.0, 2.0, 3.0])
    assert m == pytest.approx(2.0)
    assert h == pytest.approx(4.302653 / math.sqrt(3), rel=1e-5)
