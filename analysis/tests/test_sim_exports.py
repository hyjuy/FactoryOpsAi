"""S1: 실험 손잡이, 디스패칭 규칙, 고장 원인, 고장·PM 로그와 로트 로그 CSV."""
import copy
import csv
from collections import Counter
from datetime import datetime, timedelta

import pytest

from params import load_params
from sim import (FAILURE_CAUSES, LOT_LOG_FIELDS, MAINTENANCE_LOG_FIELDS, Fab, Lot, SimConfig, simulate,
                 write_logs, write_lot_log, write_maintenance_log, write_state_log)

BASE = load_params()
NO_RANDOM = dict(failures=False, pm=False, process_variability=False)


def read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---- 기본값은 8단계 결과를 그대로 재현한다 ----

def test_logging_and_default_knobs_do_not_change_results():
    kw = dict(warmup_h=24, run_h=20 * 24, seed=11)
    r0, f0 = simulate(BASE, SimConfig(**kw))
    explicit = dict(dispatch_rule="FIFO", qtime_limit_h=None, qtime_gating=False, pm_stagger=True, pm_offsets_h={},
                    clean_min_batch=None, lots_per_day=None, tool_overrides={})
    r1, f1 = simulate(BASE, SimConfig(log_lots=True, log_maintenance=True, log_states=True, **explicit, **kw))
    assert r1 == r0
    assert f1.step_waits == f0.step_waits


def test_cause_weights_do_not_change_other_results():
    p = copy.deepcopy(BASE)
    p["failure_causes"] = {"default": {"Other": 1}}
    kw = dict(warmup_h=24, run_h=20 * 24, seed=4)
    assert simulate(p, SimConfig(**kw))[0] == simulate(BASE, SimConfig(**kw))[0]


def test_overrides_equal_editing_yaml():
    p = copy.deepcopy(BASE)
    p["release"]["lots_per_day"] = 24
    p["groups"]["Photo"]["tools"] = 5
    p["groups"]["Clean"]["batch"]["min_lots"] = 2
    p["qtime"][0]["limit_h"] = 3
    kw = dict(warmup_h=24, run_h=15 * 24, seed=2)
    a, _ = simulate(p, SimConfig(**kw))
    b, fab = simulate(BASE, SimConfig(lots_per_day=24, tool_overrides={"Photo": 5}, clean_min_batch=2,
                                      qtime_limit_h=3, **kw))
    assert a == b
    assert len(fab.groups["Photo"].tools) == 5


def test_invalid_knobs_rejected():
    with pytest.raises(ValueError):
        SimConfig(dispatch_rule="SPT")
    with pytest.raises(ValueError):
        Fab(BASE, SimConfig(clean_min_batch=5))


# ---- 디스패칭 규칙: 결정적인 순서 ----

def fab_with_queue(rule: str, group: str, lots: list[Lot]) -> Fab:
    fab = Fab(BASE, SimConfig(dispatch_rule=rule, **NO_RANDOM))
    fab.groups[group].queue = list(lots)
    return fab


def three_lots():
    # 대기열 도착 순서: a, b, c.  현재 시각 0.  남은 순수 가공 시간: 단계 1 → 840분, 단계 13 → 95분
    a = Lot(id=1, release=0.0, step=1, due=1000.0)    # CR = 1000/840 = 1.190
    b = Lot(id=2, release=0.0, step=13, due=105.0)    # CR = 105/95   = 1.105  (납기는 가장 빠름)
    c = Lot(id=3, release=0.0, step=1, due=900.0)     # CR = 900/840  = 1.071
    return a, b, c


@pytest.mark.parametrize("rule, expected", [("FIFO", [1, 2, 3]), ("EDD", [2, 3, 1]), ("CR", [3, 2, 1])])
def test_dispatch_order_single_tool(rule, expected):
    group = "Deposition"
    fab = fab_with_queue(rule, group, three_lots())
    order = []
    while (job := fab.groups[group].take()) is not None:
        assert len(job) == 1
        order.append(job[0].id)
    assert order == expected


def test_cr_uses_remaining_raw_process_time():
    fab = Fab(BASE, SimConfig(dispatch_rule="CR", **NO_RANDOM))
    assert fab.remaining_rpt[0] == 930.0
    assert fab.remaining_rpt[1] == 840.0
    assert fab.remaining_rpt[14] == 20.0
    assert fab.priority(Lot(id=0, release=0.0, step=14, due=40.0)) == pytest.approx(2.0)


@pytest.mark.parametrize("rule, batch, rest", [
    ("FIFO", [0, 1, 2, 3], [4, 5]),
    ("EDD", [5, 3, 1, 4], [0, 2]),
])
def test_dispatch_order_batch_clean(rule, batch, rest):
    dues = [600.0, 300.0, 700.0, 200.0, 500.0, 100.0]
    lots = [Lot(id=i, release=0.0, step=0, due=d) for i, d in enumerate(dues)]
    fab = fab_with_queue(rule, "Clean", lots)
    job = fab.groups["Clean"].take()
    assert [l.id for l in job] == batch
    assert [l.id for l in fab.groups["Clean"].queue] == rest   # 남은 로트는 도착 순서 유지


def test_dispatch_overrides_per_group():
    fab = Fab(BASE, SimConfig(dispatch_rule="CR", dispatch_overrides={"Deposition": "FIFO"}, **NO_RANDOM))
    assert fab.groups["Deposition"].rule == "FIFO" and fab.groups["Photo"].rule == "CR"
    for g in ("Deposition", "Photo"):
        fab.groups[g].queue = list(three_lots())
    assert [fab.groups["Deposition"].take()[0].id for _ in range(3)] == [1, 2, 3]
    assert [fab.groups["Photo"].take()[0].id for _ in range(3)] == [3, 2, 1]
    with pytest.raises(ValueError):
        SimConfig(dispatch_overrides={"Photo": "LIFO"})


def test_batch_respects_min_lots_under_edd():
    lots = [Lot(id=i, release=0.0, step=0, due=100.0 - i) for i in range(2)]
    fab = fab_with_queue("EDD", "Clean", lots)
    assert fab.groups["Clean"].take() is None   # 최소 3로트


def test_edd_ties_keep_arrival_order():
    lots = [Lot(id=i, release=0.0, step=0, due=500.0) for i in (7, 3, 5)]
    fab = fab_with_queue("EDD", "Photo", lots)
    assert [fab.groups["Photo"].take()[0].id for _ in range(3)] == [7, 3, 5]


# ---- Q-time, PM 손잡이 ----

def test_qtime_gating_prevents_violations_when_deposition_overloaded():
    # test_sim의 과부하 경우(Deposition 1대). 투입 제어가 있으면 증착 앞 대기가 한도를 넘지 않는다
    kw = dict(warmup_h=0, run_h=3 * 24, tool_overrides={"Deposition": 1}, **NO_RANDOM)
    off, _ = simulate(BASE, SimConfig(**kw))
    on, _ = simulate(BASE, SimConfig(qtime_gating=True, **kw))
    assert off.qtime_violations > 0
    assert on.qtime_violations == 0
    assert on.qtime_checks > 0


def test_qtime_limit_override_changes_violation_count():
    kw = dict(warmup_h=0, run_h=3 * 24, tool_overrides={"Deposition": 1}, **NO_RANDOM)
    loose, _ = simulate(BASE, SimConfig(qtime_limit_h=1000, **kw))
    tight, _ = simulate(BASE, SimConfig(qtime_limit_h=0.5, **kw))
    assert loose.qtime_violations == 0 < tight.qtime_violations


def first_pm_h(fab, group):
    return {t.id: {pm["name"]: pm["next"] / 60.0 for pm in t.pms} for t in fab.groups[group].tools}


def test_pm_stagger_and_offsets():
    staggered = first_pm_h(Fab(BASE, SimConfig()), "Photo")
    assert staggered["Photo-01"]["weekly"] == pytest.approx(168 * 0.5 / 4)
    assert staggered["Photo-04"]["weekly"] == pytest.approx(168 * 3.5 / 4)
    together = first_pm_h(Fab(BASE, SimConfig(pm_stagger=False)), "Photo")
    assert {v["weekly"] for v in together.values()} == {84.0}
    custom = first_pm_h(Fab(BASE, SimConfig(pm_offsets_h={"Photo-02": 10, "Photo-02:monthly": 50})), "Photo")
    assert custom["Photo-02"] == {"weekly": 10.0, "monthly": 50.0, "quarterly": 10.0}
    assert custom["Photo-01"] == staggered["Photo-01"]


# ---- 납기 ----

def test_due_date_and_on_time_rate():
    # 하루 1로트, 대기 없음: CT 15.5h < 납기 1.8 × 15.5h = 27.9h
    r, fab = simulate(BASE, SimConfig(warmup_h=0, run_h=240, lots_per_day=1, clean_min_batch=1, **NO_RANDOM))
    assert fab.due_offset == pytest.approx(1.8 * 930)
    assert all(l.due == pytest.approx(l.release + 1674) for l in fab.lots)
    assert r.on_time_rate == 1.0 and r.mean_tardiness_h == 0.0


# ---- 고장 원인 ----

def test_cause_sampling_follows_weights():
    fab = Fab(BASE, SimConfig())
    n = 10000
    counts = Counter(fab.sample_cause("Photo") for _ in range(n))
    weights = BASE["failure_causes"]["Photo"]
    total = sum(weights.values())
    for cause in FAILURE_CAUSES:
        assert counts[cause] / n == pytest.approx(weights[cause] / total, abs=0.02), cause
    clean = Counter(fab.sample_cause("Clean") for _ in range(2000))
    assert clean["Vacuum"] == 0                       # 가중치 0인 원인은 나오지 않는다
    p = copy.deepcopy(BASE)
    p["failure_causes"] = {"default": {"Other": 1, "Mechanical": 1}}
    two = Fab(p, SimConfig())
    assert {two.sample_cause("Photo") for _ in range(200)} == {"Other", "Mechanical"}


# ---- CSV 형식 ----

@pytest.fixture(scope="module")
def logged_run():
    _, fab = simulate(BASE, SimConfig(warmup_h=0, run_h=21 * 24, seed=7, log_states=True, log_lots=True,
                                      log_maintenance=True))
    return fab


def test_maintenance_log_csv_contract(logged_run, tmp_path):
    path = tmp_path / "maintenance_log.csv"
    n = write_maintenance_log(logged_run, path)
    rows = read_csv(path)
    assert list(rows[0].keys()) == MAINTENANCE_LOG_FIELDS
    assert len(rows) == n > 0
    kinds = Counter(r["kind"] for r in rows)
    assert set(kinds) == {"Failure", "PreventiveMaintenance"}
    for r in rows:
        if r["kind"] == "Failure":
            assert r["cause"] in FAILURE_CAUSES and r["pm_name"] == ""
        else:
            assert r["cause"] == "" and r["pm_name"] in {"weekly", "monthly", "quarterly"}
        t0, t1 = datetime.fromisoformat(r["start_time"]), datetime.fromisoformat(r["end_time"])
        assert (t1 - t0).total_seconds() / 3600 == pytest.approx(float(r["duration_h"]), abs=1e-3)
        assert t0 >= datetime(2026, 1, 1)


def test_maintenance_log_matches_e10_downtime(logged_run, tmp_path):
    # 기록한 고장·PM 시간 합 = E10 로그의 Unscheduled/ScheduledDowntime 시간 합 (설비별)
    write_maintenance_log(logged_run, tmp_path / "m.csv")
    write_state_log(logged_run, tmp_path / "s.csv")
    maint, state = Counter(), Counter()
    for r in read_csv(tmp_path / "m.csv"):
        maint[(r["tool_id"], r["kind"])] += float(r["duration_h"])
    to_kind = {"UnscheduledDowntime": "Failure", "ScheduledDowntime": "PreventiveMaintenance"}
    for r in read_csv(tmp_path / "s.csv"):
        if r["state"] in to_kind:
            state[(r["tool_id"], to_kind[r["state"]])] += float(r["duration_h"])
    # 시뮬레이션 끝에 진행 중이던 고장·PM은 maintenance_log에 없으므로 그만큼만 차이가 날 수 있다
    for key, h in maint.items():
        assert h <= state[key] + 1e-3, key
    assert sum(maint.values()) == pytest.approx(sum(state.values()), rel=0.05)


def test_lot_log_csv_contract(logged_run, tmp_path):
    path = tmp_path / "lot_log.csv"
    n = write_lot_log(logged_run, path)
    rows = read_csv(path)
    assert list(rows[0].keys()) == LOT_LOG_FIELDS
    assert len(rows) == n > 0
    by_lot = {}
    for r in rows:
        by_lot.setdefault(r["lot_id"], []).append(r)
        step, layer = int(r["step"]), int(r["layer"])
        assert 1 <= step <= 15 and layer == (step - 1) // 5 + 1
        assert (r["batch_id"] != "") == (r["group"] == "Clean")
        assert r["tool_id"].startswith(r["group"] + "-")
        t = [datetime.fromisoformat(r[k]) for k in ("release_time", "arrive_time", "start_time", "end_time")]
        assert t == sorted(t)
        due = datetime.fromisoformat(r["due_time"]) - datetime.fromisoformat(r["release_time"])
        assert abs(due - timedelta(minutes=1.8 * 930)) <= timedelta(seconds=1)   # 초 단위로 잘라 쓴다
    # 끝난 로트는 15단계를 순서대로 모두 거친다. 같은 배치의 로트는 같은 설비·시각
    done = [l for l in logged_run.lots if l.finish is not None]
    assert done
    for lot in done:
        steps = [int(r["step"]) for r in by_lot[f"L{lot.id:05d}"]]
        assert sorted(steps) == list(range(1, 16))
    batches = {}
    for r in rows:
        if r["batch_id"]:
            batches.setdefault(r["batch_id"], set()).add((r["tool_id"], r["start_time"], r["end_time"]))
    assert all(len(v) == 1 for v in batches.values())


def test_write_logs_and_window(logged_run, tmp_path):
    n = write_logs(logged_run, tmp_path, from_h=7 * 24, until_h=14 * 24, suffix="_w")
    assert set(n) == {"e10_state_log", "maintenance_log", "lot_log"}
    lots = read_csv(tmp_path / "lot_log_w.csv")
    assert len(lots) == n["lot_log"] > 0
    lo, hi = datetime(2026, 1, 8), datetime(2026, 1, 15)
    assert all(lo <= datetime.fromisoformat(r["start_time"]) < hi for r in lots)


def test_writers_require_logging_on(tmp_path):
    _, fab = simulate(BASE, SimConfig(warmup_h=0, run_h=24, **NO_RANDOM))
    with pytest.raises(ValueError):
        write_lot_log(fab, tmp_path / "x.csv")
    with pytest.raises(ValueError):
        write_maintenance_log(fab, tmp_path / "y.csv")
