import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b05_hold_rule as b05  # noqa: E402
from params import load_params  # noqa: E402
from sim import SimConfig, simulate  # noqa: E402


def fab(rule, seed=1, kind=b05.HoldFab, **change):
    return kind(load_params(), SimConfig(seed=seed, warmup_h=48, run_h=480, log_lots=True), rule, b05.Assume(**change)).run()


def test_without_holds_the_factory_is_exactly_the_existing_simulator():
    mine = fab(b05.BASE)
    _, old = simulate(load_params(), SimConfig(seed=1, warmup_h=48, run_h=480))
    assert [(x.release, x.finish) for x in mine.lots] == [(x.release, x.finish) for x in old.lots]


@pytest.mark.parametrize("rule", [r for r, (trigger, judge) in b05.RULES.items() if trigger == "product" and judge != "now"])
def test_held_lots_wait_for_remeasure_record_and_manager(rule):
    f = fab(rule)
    assert sum(e == "hold" for _, _, e, *_ in f.audit) > 10
    assert b05.violations(f.audit, f.lot_log) == 0


class Leaky(b05.HoldFab):
    """보류한 로트를 풀어 주기도 전에 다음 공정으로 보내는 고장 난 규칙."""

    def settle(self, lot, layer, attempt, true, value):
        self.release(lot, layer, true)
        yield self.env.timeout(600)
        self.log(lot, "record", "technician")
        self.log(lot, "release", "technician")


def test_the_checker_catches_a_broken_rule():
    f = fab(b05.FINAL, kind=Leaky)
    assert b05.violations(f.audit, f.lot_log) > 10


def test_a_jumped_measurement_is_released_after_remeasuring():
    clean = dict(special=0., noise=0., limit=6.5, spec=6.5, jump_size=20.)
    f = fab(b05.FINAL, jump=.05, **clean)
    ends = [e for _, _, e, *_ in f.audit if e in ("release", "dispose")]
    assert len(ends) > 20 and ends.count("dispose") <= .15 * len(ends)  # 재측정까지 또 튈 확률은 5%
    assert not fab(b05.FINAL, jump=0., **clean).audit


def test_real_gauge_error_would_have_held_almost_every_lot():
    t = b05.replay().set_index("value")
    assert t.loc["선택비, 89점 측정 그대로", "held_wafers"] == 67 and t.loc["선택비, 당일 9점 측정", "held_wafers"] == 1
