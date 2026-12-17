"""A02: 후보 설정이 원본을 바꾸지 않고, 납기 시간을 유지하며, 로트 시간 식이 맞는지 확인한다."""
import copy

import pytest

from experiments.a02_photo_model import candidate, cases, raw_process_min, static_row
from params import load_params

BASE = load_params()


def test_cases_keep_baseline_and_due_hours():
    before = copy.deepcopy(BASE)
    out = cases(BASE)
    assert BASE == before
    due = BASE["due_date"]["target_xfactor"] * raw_process_min(BASE)
    for c in out:
        p = c["params"]
        assert p["due_date"]["target_xfactor"] * raw_process_min(p) == pytest.approx(due)
    by = {c["case"]: c["params"]["groups"]["Photo"] for c in out}
    assert by["current65"]["process_min"] == 65
    assert by["wph150_ov2"]["process_min"] == pytest.approx(12.0)      # 2 + 25 × 60 / 150
    assert by["wph150_ov2_sized"]["tools"] == 2                        # 최소 2대


def test_static_row_matches_hand_calculation():
    row = static_row({"case": "current65", "wph": "", "overhead_min": "", "params": BASE})
    assert row["photo_util"] == pytest.approx(0.857, abs=0.001) and row["bottleneck"] == "Photo"
    fast = static_row({"case": "x", "wph": 150, "overhead_min": 2, "params": candidate(BASE, 12.0)})
    assert fast["bottleneck"] == "Deposition"
