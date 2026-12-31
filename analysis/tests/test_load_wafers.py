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
    (measured, model) = lw.build().items()
    assert measured[0][0] == "Measured" and model[0][0] == "Model"
    assert len({k[:2] for k in measured[1]}) == 96 and len({k[:2] for k in model[1]}) == 88
    assert sum(k[2] == "MeasuredDepth" for k in measured[1]) == 88
    assert len(measured[1]) == 96 * 13 + 88 and len(model[1]) == 88 * 3
    assert not {k[2] for k in measured[1]} & {k[2] for k in model[1]}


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
