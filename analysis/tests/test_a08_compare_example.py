"""비교 형식 예시: 원본 설정 불변, 무변경이면 차이 0, 공정별 재공 합 = 전체 재공."""
import copy

import pytest

from experiments import a08_compare_example as ex
from params import load_params

BASE = load_params()


def test_apply_changes_copies_and_checks_old_value():
    before = copy.deepcopy(BASE)
    assert ex.apply_changes(BASE, ex.CHANGES)["groups"]["Photo"]["tools"] == 5
    assert BASE == before
    with pytest.raises(ValueError):
        ex.apply_changes(BASE, [{"key": "groups.Photo.tools", "old": 3, "new": 5}])


def test_same_input_gives_same_rows_and_group_wip_sums(monkeypatch):
    monkeypatch.setattr(ex, "SEEDS", [1])
    monkeypatch.setattr(ex, "CONDITIONS", {"quality": True, "warmup_h": 48, "run_h": 120})
    a = ex.run(BASE, "x")
    assert a == ex.run(ex.apply_changes(BASE, []), "x")
    for row in a[0]:
        assert sum(row[f"wip_{g}"] for g in BASE["groups"]) == row["wip_end"]
        assert row["diff"] == 0
