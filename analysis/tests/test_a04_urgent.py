"""A04: 새 손잡이가 꺼져 있으면 결과가 같고, 켜면 의도한 대로만 움직인다."""
import pytest

from experiments import a04_urgent as ex
from params import load_params
from sim import FAILURE, Fab, SimConfig, simulate

BASE = load_params()
SHORT = dict(warmup_h=24, run_h=10 * 24, seed=3, quality=True)


def test_knobs_off_reproduce_result():
    a, _ = simulate(BASE, SimConfig(**SHORT))
    b, _ = simulate(BASE, SimConfig(**SHORT, urgent_lots=0, urgent_first=True, forced_down={}, pm_defer={}))
    assert (a.cycle_time_h, a.lots_completed, a.wip) == (b.cycle_time_h, b.lots_completed, b.wip)


def test_forced_down_urgent_and_hold_keep_counts():
    cfg = SimConfig(**SHORT, urgent_lots=5, urgent_at_h=48, urgent_first=True, log_maintenance=True,
                    forced_down={"Photo-01": (48, 24)}, release_hold=(48, 72, 48))
    _, fab = simulate(BASE, cfg)
    plain, plain_fab = simulate(BASE, SimConfig(**SHORT))
    assert sum(l.urgent for l in fab.lots) == 5
    assert abs((len(fab.lots) - 5) - len(plain_fab.lots)) <= 1 and fab.held == 0
    forced = [r for r in fab.maintenance_log if r[0] == "Photo-01" and r[2] == FAILURE
              and 48 * 60 <= r[5] < 72 * 60 and r[6] - r[5] == pytest.approx(24 * 60)]
    assert len(forced) == 1
    late = [l for l in fab.lots if not l.urgent and l.release - (l.due - fab.due_offset) > 1]
    assert len(late) == 22 and all(72 * 60 <= l.release < 120 * 60 for l in late)   # 예정 시각 기준 납기 유지


def test_urgent_first_takes_urgent_lot_before_earlier_arrivals():
    fab = Fab(BASE, SimConfig(urgent_first=True))
    group = fab.groups["Photo"]

    class L:
        def __init__(self, urgent):
            self.urgent = urgent

    a, b = L(False), L(True)
    group.queue = [a, b]
    assert group.take() == [b] and group.queue == [a]


def test_pm_defer_moves_pm_out_of_window():
    cfg = SimConfig(**SHORT, log_maintenance=True, pm_offsets_h={"Photo-02:weekly": 50},
                    pm_defer={"Photo": (48, 96)})
    _, fab = simulate(BASE, cfg)
    starts = [r[5] / 60 for r in fab.maintenance_log if r[0] == "Photo-02" and r[4] == "weekly"]
    assert starts and 96 <= starts[0] < 100


def test_same_seed_reproduces_policy_run():
    assert ex.run(BASE, 1, ex.POLICIES["combined"]) == ex.run(BASE, 1, ex.POLICIES["combined"])


def test_forced_time_passing_during_a_random_repair():
    # 시드 11: 가공 중 난수 고장을 고치는 동안 지정 고장 시각이 지나간다 (음수 대기 오류가 났던 경우)
    ex.run(BASE, 11, ex.POLICIES["fifo"])
