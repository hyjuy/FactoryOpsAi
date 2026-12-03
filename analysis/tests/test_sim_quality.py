"""R3-2 시뮬레이션 손잡이: 품질 모델(재작업·폐기), 짧은 정지, CONWIP. 짧게 돌린다."""
import copy
import csv

import pytest

from params import load_params
from sim import QUALITY_LOG_FIELDS, QUALITY_RESULTS, SimConfig, simulate, write_logs

BASE = load_params()
SHORT = dict(warmup_h=24, run_h=10 * 24)


def test_knobs_off_or_zero_rates_reproduce_baseline():
    r0, _ = simulate(BASE, SimConfig(seed=3, **SHORT))
    # 불량률 0, 짧은 정지 확률 0이면 켜도 같은 결과 (별도 난수열)
    r1, _ = simulate(BASE, SimConfig(seed=3, quality=True, quality_overrides={"defect_rate_per_layer": 0.0},
                                     minor_stops=True, minor_stop_scale={g: 0.0 for g in BASE["groups"]}, **SHORT))
    assert r1.cycle_time_h == r0.cycle_time_h
    assert r1.throughput_per_day == r0.throughput_per_day
    assert r1.utilization == r0.utilization
    assert r1.lots_scrapped == 0 and r1.reworks == 0


def test_all_defects_no_rework_scraps_every_lot_at_first_layer():
    r, fab = simulate(BASE, SimConfig(seed=1, quality=True, log_quality=True, log_lots=True,
                                      quality_overrides={"defect_rate_per_layer": 1.0, "rework_share": 0.0}, **SHORT))
    assert r.lots_completed == 0 and r.throughput_per_day == 0
    assert r.lots_scrapped > 0
    assert {res for *_, res in fab.quality_log} == {"Scrap"}
    assert {step for _, step, *_ in fab.lot_log} <= {0, 1, 2, 3, 4}      # 1층 다섯 단계만


def test_rework_repeats_etch_and_metrology_once_then_scraps():
    r, fab = simulate(BASE, SimConfig(seed=1, quality=True, log_quality=True, log_lots=True,
                                      quality_overrides={"defect_rate_per_layer": 1.0, "rework_share": 1.0,
                                                         "max_rework": 1}, **SHORT))
    lot = fab.lots[0]
    steps = [(step, group) for l, step, group, *_ in fab.lot_log if l is lot]
    # Clean, Dep, Photo, Etch, Metrology(불량 → 재작업), Etch, Metrology(다시 불량 → 폐기)
    assert [s for s, _ in steps] == [0, 1, 2, 3, 4, 3, 4]
    assert lot.scrapped
    assert [res for l, *_, res in fab.quality_log if l is lot] == ["Rework", "Scrap"]


def test_quality_log_csv(tmp_path):
    cfg = SimConfig(seed=2, quality=True, log_quality=True, quality_overrides={"defect_rate_per_layer": 0.2},
                    **SHORT)
    _, fab = simulate(BASE, cfg)
    n = write_logs(fab, tmp_path, from_h=cfg.warmup_h)
    with open(tmp_path / "quality_log.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == QUALITY_LOG_FIELDS
    assert n["quality_log"] == len(rows) > 0
    assert {r["result"] for r in rows} <= set(QUALITY_RESULTS)
    assert {r["step"] for r in rows} <= {"5", "10", "15"}


def test_minor_stops_add_productive_time():
    p = copy.deepcopy(BASE)
    p["minor_stops"] = {"default": {"prob_per_lot": 0.0, "mean_min": 0.0}, "Photo": {"prob_per_lot": 1.0, "mean_min": 13.0}}
    r0, _ = simulate(p, SimConfig(seed=1, failures=False, pm=False, process_variability=False, **SHORT))
    r1, fab = simulate(p, SimConfig(seed=1, failures=False, pm=False, process_variability=False, minor_stops=True,
                                    **SHORT))
    # 모든 Photo 가공에 평균 13분이 더해진다 → 가동률이 약 (65 + 13) / 65 = 1.2배
    assert r1.utilization["Photo"] / r0.utilization["Photo"] == pytest.approx(1.2, abs=0.05)
    assert r1.utilization["Etch"] == pytest.approx(r0.utilization["Etch"], abs=0.01)
    assert sum(t.minor_stop_min for t in fab.groups["Photo"].tools) > 0


def test_conwip_keeps_wip_constant():
    # 처음 30로트는 일정 간격(65분)으로 들어가 약 33시간이 걸리므로 warm-up을 그보다 길게 둔다
    r, fab = simulate(BASE, SimConfig(seed=1, conwip_lots=30, quality=True, warmup_h=48, run_h=10 * 24))
    assert fab.wip == 30
    assert r.wip == pytest.approx(30, abs=0.01)


def test_invalid_quality_values_rejected():
    with pytest.raises(ValueError):
        simulate(BASE, SimConfig(quality=True, quality_overrides={"rework_share": 1.5}, **SHORT))
    with pytest.raises(ValueError):
        SimConfig(conwip_lots=0)
