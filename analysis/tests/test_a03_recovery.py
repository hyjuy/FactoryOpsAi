"""A03: 구간이 겹침·누락 없이 고장 시간과 같고, 잘못된 구간은 거부한다."""
import numpy as np
import pytest

from experiments.a03_recovery import PHASES, assumptions, check, decompose, split, started_after
from params import load_params
from sim import FAILURE, SimConfig, simulate

SPEC = assumptions()


def test_split_covers_interval_with_and_without_part_wait():
    for prob, n in ((0.0, 4), (1.0, 5)):
        phases = split(100.0, 700.0, SPEC | {"part_wait_prob": prob}, np.random.default_rng(1))
        check(100.0, 700.0, phases)
        assert len(phases) == n
        assert sum(b - a for _, a, b in phases) == pytest.approx(600.0)


@pytest.mark.parametrize("bad", [
    [("repair", 0.0, 6.0), ("verification", 5.0, 10.0)],     # 겹침
    [("repair", 0.0, 4.0), ("verification", 5.0, 10.0)],     # 누락
    [("repair", 0.0, 9.0)],                                  # 합계 부족
    [],
])
def test_check_rejects_bad_phases(bad):
    with pytest.raises(ValueError):
        check(0.0, 10.0, bad)


def test_decompose_keeps_every_failure_duration():
    _, fab = simulate(load_params(), SimConfig(seed=1, warmup_h=0, run_h=30 * 24, log_maintenance=True))
    rows = decompose(fab, 1, SPEC)
    total = sum(r[6] - r[5] for r in fab.maintenance_log if r[2] == FAILURE)
    assert sum(r["end_min"] - r["start_min"] for r in rows) == pytest.approx(total)
    assert {r["phase"] for r in rows} == set(PHASES)
    assert rows == decompose(fab, 1, SPEC)


def test_started_after_keeps_whole_failures():
    rows = [{"failure_id": "a", "start_min": 0.0}, {"failure_id": "a", "start_min": 12.0},
            {"failure_id": "b", "start_min": 11.0}]
    assert [r["failure_id"] for r in started_after(rows, 10.0)] == ["b"]
