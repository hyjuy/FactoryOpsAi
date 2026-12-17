"""A05: 웨이퍼 수 기준 PM과 허용 창."""
import pytest

from params import load_params
from sim import PREVENTIVE, SimConfig, simulate

GROUPS = ["Etch", "Deposition"]


def _run(policy, lots=22, days=40):
    cfg = SimConfig(seed=3, warmup_h=0, run_h=days * 24, lots_per_day=lots, pm_policy=policy, log_maintenance=True,
                    log_lots=True)
    return simulate(load_params(), cfg)


def _policy(trigger, window=0.0, **kw):
    return {"groups": GROUPS, "trigger": trigger, "window": window} | kw


def _pms(fab, group="Etch"):
    return [r for r in fab.maintenance_log if r[1] == group and r[2] == PREVENTIVE]


def test_calendar_without_window_reproduces_baseline():
    base, a = _run(None)
    same, b = _run(_policy("calendar"))
    assert base == same and a.maintenance_log == b.maintenance_log


def test_count_trigger_follows_wafers_not_days():
    low, high = len(_pms(_run(_policy("count"), lots=16)[1])), len(_pms(_run(_policy("count"), lots=24)[1]))
    assert low < high                                                    # 처리량이 늘면 PM이 잦아진다
    assert len(_pms(_run(_policy("calendar"), lots=16)[1])) == len(_pms(_run(_policy("calendar"), lots=24)[1]))


def test_count_interval_matches_lot_limit():
    _, fab = _run(_policy("count"), days=60)
    tool = fab.groups["Etch"].tools[0]
    weekly = next(p for p in tool.pms if p["name"] == "weekly")
    assert round(weekly["limit"] * 25) == 2310                           # 22로트 × 3층 × 25장 ÷ 5대 × 7일
    starts = [r[5] for r in _pms(fab) if r[0] == tool.id and r[4] == "weekly"]
    done = sorted(r[6] for r in fab.lot_log if r[3] == tool.id)
    between = [sum(a < t <= b for t in done) for a, b in zip(starts, starts[1:])]
    assert between and all(abs(n - weekly["limit"]) <= 3 for n in between)


def test_window_moves_pm_but_within_limits():
    _, fab = _run(_policy("calendar", window=0.1))
    tool = fab.groups["Etch"].tools[0]
    iv = 168 * 60
    starts = [r[5] for r in _pms(fab) if r[0] == tool.id and r[4] == "weekly"]
    early = [s - (iv * 0.1 + k * iv) for k, s in enumerate(starts)]      # 첫 PM은 주기 × 0.5/5
    assert any(e < -1 for e in early)                                    # 당겨서 한 PM이 있다
    assert all(-0.1 * iv - 1 <= e <= 0.1 * iv + 500 for e in early)      # 상한은 가공·다른 PM이 끝난 뒤


def test_spread_changes_duration_only_within_range():
    _, fab = _run(_policy("calendar", spread=0.2))
    hours = {(r[6] - r[5]) / 60 for r in _pms(fab) if r[4] == "weekly"}
    assert len(hours) > 5 and all(8.74 * 0.8 <= h <= 8.74 * 1.2 for h in hours)


def test_unsupported_policy_settings_are_rejected():
    with pytest.raises(ValueError, match="pm_defer"):
        SimConfig(pm_policy=_policy("count"), pm_defer={"Etch": (0, 48)})
    with pytest.raises(ValueError, match="그룹"):
        _run(_policy("count") | {"groups": ["Etching"]}, days=1)
