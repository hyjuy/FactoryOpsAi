import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import load_wafers as lw  # noqa: E402


class FakeApi:
    """저장과 조회만 흉내 낸다. 허용 항목과 중복 검사는 .NET 시험에서 본다."""

    def __init__(self):
        self.rows, self.posts = {}, 0

    def get(self, path, **params):
        if path == "/api/equipment":
            return [{"id": 1, **lw.EQUIPMENT}]
        items = [r for r in self.rows.values() if r["runId"] == params["runId"]]
        start = (params["page"] - 1) * params["pageSize"]
        return {"items": items[start:start + params["pageSize"]], "totalCount": len(items)}

    def post(self, path, body):
        self.posts += 1
        for r in body["records"]:
            self.rows[body["runId"], r["lotId"], r["waferNo"], r["parameter"]] = {**r, "runId": body["runId"], "source": body["source"]}
        return {"imported": len(body["records"])}


def test_real_files_give_every_wafer_and_keep_prediction_apart_from_measurement():
    (measured, model, corrected) = lw.build().items()
    assert measured[0][0] == "Measured" and model[0][0] == corrected[0][0] == "Model"
    assert len({k[:2] for k in measured[1]}) == 96 and len({k[:2] for k in model[1]}) == 88
    assert sum(k[2] == "MeasuredDepth" for k in measured[1]) == 88
    assert len(measured[1]) == 96 * 14 + 88 and len(model[1]) == 88 * 3 and len(corrected[1]) == 88 * 2
    assert not {k[2] for k in measured[1]} & {k[2] for k in [*model[1], *corrected[1]]}
    assert {k[:2] for k in corrected[1]} == {k[:2] for k in model[1]}
    assert sum(map(len, lw.build().values())) == 1872


def test_new_values_match_the_analysis_and_leave_the_review_counts_alone():
    batches = lw.build()
    measured, model = batches["Measured", lw.MEASURED_RUN], batches["Model", lw.MODEL_RUN]
    strikes = [v for k, v in measured.items() if k[2] == "FailedStrikes"]
    assert [strikes.count(n) for n in range(4)] == [9, 63, 21, 3] and len(strikes) == 96
    for (day, wafer, name), jumps in batches["Model", lw.CORRECTED_RUN].items():    # 튀지 않은 웨이퍼는 고친 깊이가 실측과 같다
        if name == "GaugeJumpPoints" and jumps == 0:
            assert batches["Model", lw.CORRECTED_RUN][day, wafer, "CorrectedDepth"] == pytest.approx(measured[day, wafer, "MeasuredDepth"], abs=6e-4)
    review = [sum(model[d, w, "UnusualProcess"] != 0 or abs(v - 43.7) > tolerance for (d, w, name), v in model.items() if name == "PredictedDepth")
              for tolerance in (.2, .3, .5)]
    assert review == [61, 49, 26]


def test_a_database_with_the_old_1600_values_gets_only_the_new_ones():
    api, batches = FakeApi(), lw.build()
    new = {"FailedStrikes", "CorrectedDepth", "GaugeJumpPoints"}
    old = {key: {k: v for k, v in values.items() if k[2] not in new} for key, values in batches.items()}
    assert lw.load(api, {key: values for key, values in old.items() if values}, log=lambda _: None) == 1600
    assert lw.load(api, batches, log=lambda _: None) == 272


def test_loading_twice_adds_nothing(monkeypatch):
    monkeypatch.setattr(lw, "CHUNK", 500)
    api, batches = FakeApi(), lw.build()
    total = sum(map(len, batches.values()))
    assert lw.load(api, batches, log=lambda _: None) == total
    posts = api.posts
    assert lw.load(api, batches, log=lambda _: None) == 0 and api.posts == posts and len(api.rows) == total


def test_a_changed_stored_value_is_reported():
    api, batches = FakeApi(), lw.build()
    lw.load(api, batches, log=lambda _: None)
    next(iter(api.rows.values()))["value"] += 1e-6
    with pytest.raises(SystemExit):
        lw.load(api, batches, log=lambda _: None)


def test_last_digit_difference_between_pandas_versions_is_not_reported():
    api, batches = FakeApi(), lw.build()
    lw.load(api, batches, log=lambda _: None)
    for row in api.rows.values():
        row["value"] *= 1 + 1e-15
    assert lw.load(api, batches, log=lambda _: None) == 0
