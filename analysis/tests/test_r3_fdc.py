"""R3-3 1부 FDC/SPC 함수를 작은 입력으로 확인한다. 원본(BOSCH 데이터)이 있으면 결론 숫자도 확인한다."""
import numpy as np
import pandas as pd
import pytest

from experiments.r3_fdc_bosch import (EXPORT_PARAMS, RAW, decode, ewma, ewma_sigma, gauge_comparison, lot_slopes,
                                      leave_one_lot_out, phase1_limit, phase_masks, sensor_log, spc_monitor,
                                      trend_to_limit, wafer_features, we_violations)


def _bosch_like(cycles=5, hz=5):
    """점화 1초 뒤 (SF6 4.5초 + C4F8 1.5초) × cycles, 앞뒤로 플라스마 꺼짐 2초."""
    rows = []
    off = {"SourceRFLoadPower": 0.0, "Gas5Flow": 0.0, "Gas4Flow": 0.0, "Pressure": 0.0}
    rows += [off] * (2 * hz)
    for _ in range(cycles):
        rows += [{"SourceRFLoadPower": 2800.0, "Gas5Flow": 600.0, "Gas4Flow": 0.0, "Pressure": 0.042}] * int(4.5 * hz)
        rows += [{"SourceRFLoadPower": 2800.0, "Gas5Flow": 0.0, "Gas4Flow": 300.0, "Pressure": 0.030}] * int(1.5 * hz)
    rows += [off] * (2 * hz)
    return pd.DataFrame(rows)


def test_decode_looks_up_the_dictionary():
    dictionary = np.array([0.0, 1.5, -2.0, 42.0], dtype=np.float32)
    assert decode(np.array([[3, 0], [1, 2]], dtype=np.uint16), dictionary).tolist() == [[42.0, 0.0], [1.5, -2.0]]


def test_phases_and_features_use_only_the_sf6_step():
    df = _bosch_like(cycles=5)
    m = phase_masks(df)
    assert m["on"].sum() == 5 * 29 and m["sf6"].sum() == 5 * 22 and m["c4f8"].sum() == 5 * 7
    f = wafer_features(df)
    assert f["Pressure"] == pytest.approx(0.042)          # C4F8 단계의 0.030과 꺼진 구간의 0은 섞이지 않는다
    assert f["Sf6Seconds"] == pytest.approx(22.0)


def test_phase1_sigma_methods():
    x = np.array([0.0, 1.0, 0.0, 1.0, 10.0, 11.0, 10.0, 11.0])   # 로트 두 개, 로트 사이 차이 10
    mr = phase1_limit(x, "mr")
    total = phase1_limit(x, "total")
    assert mr.center == pytest.approx(5.5) and total.center == pytest.approx(5.5)
    assert mr.sigma == pytest.approx((6 * 1 + 9) / 7 / 1.128)        # 이동범위: 1 여섯 번과 로트 경계의 9
    assert total.sigma == pytest.approx(np.std(x, ddof=1))
    assert total.sigma > 2 * mr.sigma                                 # 로트 사이 변동은 MR σ에 거의 안 들어간다


@pytest.mark.parametrize("values, expected", [
    # R3-4 SpcRuleTests와 같은 입력: 마지막 점이 네 규칙을 모두 위반한다
    ([0.5, 0.5, 1.5, 1.5, 2.5, 0.5, 2.5, 3.5], ["WE1", "WE2", "WE3", "WE4"]),
    # 최근 3점 중 2σ 밖이 1점뿐이면 WE2가 아니다
    ([0.5, 0.5, 1.5, 1.5, 2.5, 0.5, 1.5, 3.5], ["WE1", "WE3", "WE4"]),
    ([0.0, 3.0], []),                     # 경계값 3σ는 밖이 아니다
    ([0.0, -3.01], ["WE1"]),
    ([2.5, -2.5, 2.5], ["WE2"]),         # 같은 쪽 2점 (중간은 반대쪽)
    ([1.5, 1.5, -0.5, 1.5, 0.5], []),    # 현재 점이 1σ 안이면 WE3 아님
    ([1.5, 1.5, -0.5, 1.5, 1.5], ["WE3"]),
    ([0.1] * 7 + [-0.1], []),            # 8번째에서 쪽이 바뀌면 WE4 아님
])
def test_western_electric_rules_match_the_api(values, expected):
    z = np.array(values)
    assert we_violations(z, len(z) - 1) == expected


def test_ewma_and_its_limits():
    e = ewma(np.array([1.0, 1.0, 1.0]), center=0.0, lam=0.5)
    assert e.tolist() == [0.5, 0.75, 0.875]
    s = ewma_sigma(1.0, 200, lam=0.2)
    assert s[0] == pytest.approx(0.2)                          # 첫 점: σ × λ
    assert s[-1] == pytest.approx(np.sqrt(0.2 / 1.8))          # 오래 지나면 σ √(λ/(2−λ))


def _frame(values, lots):
    return pd.DataFrame({"x": values, "lot": lots, "day": [f"d{l}" for l in lots],
                         "wafer": list(range(1, len(values) + 1)), "seq": list(range(1, len(values) + 1))})


def test_spc_monitor_judges_only_phase2():
    values = [0.0, 0.2, -0.2, 0.1, -0.1, 0.0, 5.0, 0.0]
    d = _frame(values, [1] * 6 + [2] * 2)
    phase1 = (d["lot"] == 1).to_numpy()
    limits, events = spc_monitor(d, ["x"], phase1, "total")
    assert limits.iloc[0]["center"] == pytest.approx(0.0)
    we1 = events[events["rule"] == "WE1"]
    assert we1["seq"].tolist() == [7]
    assert events["seq"].min() >= 7


def test_lot_slopes_recover_the_within_lot_drift():
    rows = []
    rng = np.random.default_rng(1)
    for lot in range(1, 7):
        for w in range(1, 11):
            rows.append({"lot": lot, "wafer": w, "y": 44.0 + lot * 0.3 - 0.12 * w + rng.normal(0, 0.01)})
    s = lot_slopes(pd.DataFrame(rows), ["y"]).iloc[0]
    assert s["slope_per_wafer"] == pytest.approx(-0.12, abs=0.005)
    assert s["lots_same_sign"] == 6
    assert s["change_wafer1_to_10"] == pytest.approx(-1.08, abs=0.05)


def test_leave_one_lot_out_does_not_see_the_test_lot():
    rows = [{"lot": lot, "wafer": w, "s": float(w), "y": 2.0 * w + 1.0} for lot in range(1, 5) for w in range(1, 11)]
    d = pd.DataFrame(rows)
    pred = leave_one_lot_out(d, "y", ["s"])
    assert np.corrcoef(pred, d["y"])[0, 1] > 0.999              # 선형 관계는 다른 로트로도 맞춘다
    assert np.abs(pred - d["y"]).max() < 0.35                   # 리지 벌점만큼 기울기가 조금 줄어든다 (30 ÷ 31)
    d.loc[d["lot"] == 4, "y"] = 100.0
    base = leave_one_lot_out(d, "y", [])
    assert base[d["lot"] == 4].tolist() == pytest.approx([d.loc[d["lot"] != 4, "y"].mean()] * 10)


def test_trend_reaches_limit():
    lm = pd.DataFrame({"day": ["2024-07-01", "2024-07-11", "2024-07-21"], "p": [1.0, 2.0, 3.0]})
    t = trend_to_limit(lm, "p", ucl=4.0)
    assert t["slope_per_day"] == pytest.approx(0.1)
    assert t["days_from_first_to_ucl"] == pytest.approx(30.0)
    assert t["ucl_date"] == "2024-07-31"


def test_sensor_log_matches_issue_22_contract():
    d = pd.DataFrame({"day": ["2024-07-02"], "wafer": [3], "lot": [1], "Pressure": [0.0421], "SourceRFLoadPower": [2791.4]})
    log = sensor_log(d)
    assert list(log.columns) == ["tool_id", "group", "lot_id", "parameter", "value", "measured_at"]
    assert set(log["parameter"]) == set(EXPORT_PARAMS) <= {"ChamberPressure", "RfPower", "EscTemperature"}
    assert log["measured_at"].iloc[0] == "2024-07-02T09:36:00"
    assert log.set_index("parameter").loc["ChamberPressure", "value"] == pytest.approx(42.1)


# ---- 원본이 있을 때만: 문서(R3_FDC_SPC.md)의 결론 숫자

needs_raw = pytest.mark.skipif(not (RAW / "Process_data.nc").exists(), reason="BOSCH 원본 없음 (저장소에 넣지 않는다)")


@needs_raw
def test_conclusions_on_the_bosch_data(tmp_path):
    from experiments.r3_fdc_bosch import main

    r = main(RAW, tmp_path)
    data = r["data"]
    assert len(data) == 96 and data["lot"].nunique() == 10
    # 두 계측은 1~2로트에서 같고, 3로트부터 89점의 식각 후 산화막이 얇다 → 89점 선택비 하락은 계측 문제
    g = r["gauge"].set_index("day")
    assert abs(g.loc["2024-07-02", "d_postox_um"]) < 0.001 and abs(g.loc["2024-07-05", "d_postox_um"]) < 0.001
    assert (g.loc["2024-07-09":, "d_postox_um"] < -0.02).all()
    # Si 식각 깊이는 두 계측 모두 로트마다 웨이퍼 순번에 따라 줄어든다
    s = r["slopes"].set_index("parameter")
    for col in ("si_etch_um", "si_etch_9_um"):
        assert s.loc[col, "slope_per_wafer"] < 0 and s.loc[col, "lots_same_sign"] == s.loc[col, "lots"]
    # 센서 알람은 거의 모든 웨이퍼에서, 같은 설계의 제품(9점) 알람은 거의 없다
    design = r["design"].set_index("sigma")
    assert design["wafer_share"].min() > 0.9
    assert r["product"].set_index("parameter").loc["any", "wafer_share"] < 0.05
    # DC bias는 날짜에 따라 오른다
    assert r["trend"]["slope_per_day"] > 0 and r["trend"]["r2"] > 0.6
