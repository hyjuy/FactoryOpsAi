"""R4-2 레이아웃 모델: 기하 계산, 겹침, 면적 합, 배치 규칙, 민감도를 확인한다."""
import copy
import itertools

import pytest

from experiments.r4_layout import (adjacency_violations, area_summary, bay_geometry, build_layout, chase_utilities,
                                   load_layout, reserve_variants, sensitivity_table, subfab_table, svg_plan, svg_section,
                                   utilities_table)
from params import load_params

FAB = load_params()
LAYOUT = load_layout()
ST = {"aisle_width_m": 3.0, "bay_entry_m": 2.0, "bay_end_m": 1.0, "side_gap_m": 0.5}


def test_bay_geometry_two_rows_rounds_up_tools_per_row():
    g = bay_geometry(5, {"width_m": 4.0, "depth_m": 6.0}, ST)
    assert (g["rows"], g["per_row"]) == (2, 3)
    assert g["width_m"] == pytest.approx(2 * 6.0 + 3.0)
    assert g["length_m"] == pytest.approx(2.0 + 3 * 4.0 + 2 * 0.5 + 1.0)


def test_bay_geometry_single_tool_uses_one_row():
    g = bay_geometry(1, {"width_m": 4.0, "depth_m": 6.0}, ST)
    assert (g["rows"], g["per_row"]) == (1, 1)
    assert g["width_m"] == pytest.approx(6.0 + 3.0)
    with pytest.raises(ValueError):
        bay_geometry(0, {"width_m": 4.0, "depth_m": 6.0}, ST)


@pytest.mark.parametrize("reserve", [False, True])
def test_tool_counts_follow_fab_params_and_reserve(reserve):
    lay = build_layout(FAB, LAYOUT, include_reserve=reserve)
    for g, grp in FAB["groups"].items():
        tools = [t for t in lay["tools"] if t["group"] == g]
        assert sum(t["status"] == "installed" for t in tools) == grp["tools"]
        expected_reserve = LAYOUT["reserve"].get(g, 0) if reserve else 0
        assert sum(t["status"] == "reserve" for t in tools) == expected_reserve


def _overlap(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def test_tools_do_not_overlap_and_stay_inside_their_bay():
    lay = build_layout(FAB, LAYOUT)
    bays = {b["group"]: b for b in lay["bays"]}
    for a, b in itertools.combinations(lay["tools"], 2):
        assert not _overlap(a, b), (a, b)
    eps = 1e-9
    for t in lay["tools"]:
        b = bays[t["group"]]
        assert b["x0"] - eps <= t["x"] and t["x"] + t["w"] <= b["x0"] + b["width_m"] + eps
        assert b["y0"] - eps <= t["y"] and t["y"] + t["h"] <= b["y1"] + eps
        assert 0 <= t["x"] and t["x"] + t["w"] <= lay["x_m"] + eps
        assert 0 <= t["y"] and t["y"] + t["h"] <= lay["y_m"] + eps


def test_tool_fronts_face_the_aisle():
    lay = build_layout(FAB, LAYOUT)
    bays = {b["group"]: b for b in lay["bays"]}
    for t in lay["tools"]:
        b = bays[t["group"]]
        centre = b["x0"] + b["width_m"] / 2 if b["rows"] == 2 else b["x0"] + b["width_m"]
        tool_mid = t["x"] + t["w"] / 2
        assert (t["faces"] == "right") == (tool_mid < centre)


def test_bays_do_not_overlap_spine_or_each_other():
    lay = build_layout(FAB, LAYOUT)
    for b in lay["bays"]:
        if b["side"] == "north":
            assert b["y1"] == pytest.approx(lay["spine_y0"])
        else:
            assert b["y0"] == pytest.approx(lay["spine_y1"])
    for side in ("north", "south"):
        bs = sorted((b for b in lay["bays"] if b["side"] == side), key=lambda b: b["x0"])
        for left, right in zip(bs, bs[1:]):
            # 사이에 chase 폭만큼 떨어져 있다
            assert right["x0"] - (left["x0"] + left["width_m"]) == pytest.approx(lay["structure"]["chase_width_m"])


@pytest.mark.parametrize("reserve", [False, True])
def test_area_parts_add_up_to_cleanroom(reserve):
    s = area_summary(build_layout(FAB, LAYOUT, include_reserve=reserve))
    assert s["bay_m2"] + s["chase_m2"] + s["spine_m2"] + s["unused_m2"] == pytest.approx(s["cleanroom_m2"])
    assert s["unused_m2"] >= -1e-9
    assert 0 < s["tool_share"] < 1


def test_reserve_slots_need_more_area():
    without = area_summary(build_layout(FAB, LAYOUT, include_reserve=False))
    with_r = area_summary(build_layout(FAB, LAYOUT, include_reserve=True))
    assert with_r["cleanroom_m2"] > without["cleanroom_m2"]
    assert with_r["tools_reserve"] == sum(LAYOUT["reserve"].values())


def test_default_layout_has_no_adjacency_violation_but_swapped_one_does():
    assert adjacency_violations(build_layout(FAB, LAYOUT), LAYOUT) == []
    bad = copy.deepcopy(LAYOUT)
    bad["bays"] = {"north": ["Metrology"], "south": ["Clean", "Deposition", "Photo", "Etch"]}
    v = adjacency_violations(build_layout(FAB, bad), bad)
    assert {frozenset((x["a"], x["b"])) for x in v} == {frozenset(("Deposition", "Photo")), frozenset(("Photo", "Etch"))}


def test_sensitivity_orders_min_base_max():
    df = sensitivity_table(FAB, LAYOUT)
    for reserve in (False, True):
        sub = df[df["reserve"] == reserve].set_index("case")["cleanroom_m2"]
        assert sub["min"] < sub["base"] < sub["max"]


def test_utility_and_subfab_tables_cover_every_group():
    groups = set(FAB["groups"])
    assert set(utilities_table(LAYOUT)["group"]) == groups
    sub = subfab_table(FAB, LAYOUT)
    assert set(sub["group"]) == groups
    etch_rf = sub[(sub["group"] == "Etch") & (sub["unit"] == "rf_generator")].iloc[0]
    assert etch_rf["installed_total"] == etch_rf["per_tool"] * FAB["groups"]["Etch"]["tools"]
    chases = chase_utilities(build_layout(FAB, LAYOUT), LAYOUT)
    # 쪽마다 chase는 베이 수 + 1개
    assert len(chases) == len(LAYOUT["bays"]["north"]) + 1 + len(LAYOUT["bays"]["south"]) + 1


def test_svgs_are_well_formed():
    import xml.etree.ElementTree as ET
    ET.fromstring(svg_plan(build_layout(FAB, LAYOUT), LAYOUT))
    ET.fromstring(svg_section(FAB, LAYOUT))


def test_reserve_variants_measure_added_area_against_no_reserve():
    df = reserve_variants(FAB, LAYOUT)
    assert (df[df["reserve"] == "없음"]["added_m2"] == 0).all()
    for case in ("min", "base", "max"):
        sub = df[df["case"] == case].set_index("reserve")["added_m2"]
        # 전부 잡은 면적은 어느 하나만 잡은 면적보다 작지 않다
        assert sub["전부"] >= max(sub[g] for g in LAYOUT["reserve"]) - 1e-9
