"""A08 비교 실행기: 원본 불변, 무변경이면 차이 0, 같은 조건 재현, 잘못된 입력 거부."""
import pytest

from experiments import a08_compare as a08
from params import load_params

SHORT = dict(seeds=[1, 2], conditions={"quality": True, "warmup_h": 48, "run_h": 120})


def test_no_change_gives_zero_difference_and_is_reproducible(tmp_path):
    first = a08.compare([], tmp_path / "a", **SHORT)
    assert all(r["diff"] == 0 and r["diff_ci95"] == 0 for r in first)
    assert a08.compare([], tmp_path / "b", **SHORT) == first
    assert (tmp_path / "a" / "daily_results.csv").read_bytes() == (tmp_path / "b" / "daily_results.csv").read_bytes()


def test_change_is_applied_to_candidate_only(tmp_path):
    before = load_params()
    rows = a08.compare([{"key": "groups.Photo.tools", "old": 4, "new": 5}], tmp_path, **SHORT)
    assert load_params() == before
    assert next(r for r in rows if r["metric"] == "wait_h_Photo")["diff"] < 0


@pytest.mark.parametrize("key,old,new,code", [
    ("groups.Etch.tools", 5, 6, "unknown_key"),
    ("groups.Photo.tools", 4, 4.5, "wrong_type"),
    ("groups.Photo.tools", 4, True, "wrong_type"),
    ("groups.Photo.tools", 4, 0, "out_of_range"),
    ("groups.Clean.batch.min_lots", 3, 5, "out_of_range"),
    ("groups.Photo.mttr_h", 11.76, float("nan"), "out_of_range"),
    ("groups.Photo.tools", 3, 5, "old_value_mismatch"),
])
def test_invalid_change_is_rejected_without_output(tmp_path, key, old, new, code):
    with pytest.raises(a08.CompareError) as err:
        a08.compare([{"key": key, "old": old, "new": new}], tmp_path / "x", **SHORT)
    assert err.value.problem["code"] == code and not (tmp_path / "x").exists()


def test_short_run_settings_do_not_leak_into_next_call(tmp_path):
    from experiments import a08_compare_example as ex
    seeds, conditions = list(range(1, 11)), {"quality": True, "warmup_h": 720, "run_h": 4320}
    a08.compare([], tmp_path, **SHORT)
    assert ex.SEEDS == seeds and ex.CONDITIONS == conditions
