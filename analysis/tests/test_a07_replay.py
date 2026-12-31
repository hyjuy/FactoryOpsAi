"""A07: 정지·재개·중복 전송에도 집계가 늘지 않고, 보고가 시뮬레이션 기록과 맞는다."""
import pytest

from experiments.a07_replay import ApiStore, Store, daily_report, replay, scenario
from experiments.handoff1_events import build
from params import load_params
from sim import FAILURE


@pytest.fixture(scope="module")
def data():
    return scenario(load_params(), days=5)


def test_stop_resume_and_resend_do_not_double_count(tmp_path, data):
    events, lots, _ = data
    once = Store(tmp_path / "a.jsonl")
    assert replay(events, once) == (len(events), 0)
    assert replay(events[:100], Store(tmp_path / "b.jsonl")) == (100, 0)
    resumed = Store(tmp_path / "b.jsonl")                          # 다시 열어 처음부터 보낸다
    assert replay(events, resumed) == (len(events) - 100, 100)
    assert replay(events, resumed) == (0, len(events))
    assert daily_report(list(resumed.rows.values()), lots) == daily_report(list(once.rows.values()), lots)


def test_report_matches_simulation_records(data):
    events, lots, fab = data
    report = daily_report(events, lots)
    total = {k: sum(r[k] for r in report) for k in ("released", "completed", "scrapped", "on_time", "late", "failure_down_h")}
    assert total["released"] == len(fab.lots)
    assert total["completed"] == sum(l.finish is not None and not l.scrapped for l in fab.lots)
    assert total["scrapped"] == sum(l.scrapped for l in fab.lots) > 0
    assert total["on_time"] + total["late"] == total["completed"]
    assert report[-1]["wip_end"] == sum(l.finish is None for l in fab.lots) == fab.wip
    down = sum(r[6] - r[5] for r in fab.maintenance_log if r[2] == FAILURE) / 60
    assert total["failure_down_h"] == pytest.approx(down, abs=0.01)


def test_same_key_with_other_content_rejects_whole_batch(tmp_path, data):
    events = data[0]
    store = Store(tmp_path / "s.jsonl")
    store.send(events[:1])
    with pytest.raises(ValueError, match="행 1"):
        store.send([events[1], events[0] | {"lot_id": "L99999"}])
    assert len(store.rows) == 1


def test_hold_case_from_handoff1_is_counted_once(tmp_path):
    hold = [r for r in build(load_params()) if r["run_id"] == "alarm_hold"]
    store = Store(tmp_path / "h.jsonl")
    assert replay(hold, store) == (len(hold) - 1, 1)               # 마지막 줄은 중복 사본
    [r] = daily_report(list(store.rows.values()), [])
    assert (r["holds"], r["hold_releases"], r["held_end"]) == (1, 1, 0)


def test_speed_waits_in_proportion_to_event_time(tmp_path, data):
    waits = []
    replay(data[0][:50], Store(tmp_path / "w.jsonl"), speed=60, sleep=waits.append)
    assert len(waits) == 49 and all(w >= 0 for w in waits) and sum(waits) > 0


class FakeApi:
    """설비 등록과 이벤트 저장·조회만 흉내 낸다. 규칙 검사는 .NET 시험에서 본다."""

    def __init__(self, path):
        self.store, self.equipment, self.posts = Store(path), [], 0

    def get(self, path, **params):
        if path == "/api/equipment":
            return self.equipment
        rows = [r for r in self.store.rows.values() if r["runId"] == params["runId"]]
        start = (params["page"] - 1) * params["pageSize"]
        return {"items": [r | {"occurredAt": r["occurredAt"].replace("Z", "+00:00"), "lotId": r["lotId"] or None}
                          for r in rows[start:start + params["pageSize"]]], "totalCount": len(rows)}

    def post(self, path, body):
        if path == "/api/equipment":
            self.equipment.append(body | {"id": len(self.equipment) + 1})
            return self.equipment[-1]
        self.posts += 1
        rows = [r | {"run_id": r["runId"], "event_id": r["eventId"]} for r in body["records"]]
        return dict(zip(("stored", "duplicates"), self.store.send(rows)))


def test_api_store_registers_equipment_resumes_and_reads_back_the_same_events(tmp_path, data):
    events, lots, _ = data
    api = FakeApi(tmp_path / "api.jsonl")
    store = ApiStore(api, events, log=lambda _: None)
    assert {(e["code"], e["type"]) for e in api.equipment} == {
        (e["equipment_code"], e["equipment_code"].split("-")[0].title()) for e in events if e["equipment_code"]}
    assert replay(events, store, limit=100) == (100, 0) and api.posts == 100       # 기본은 한 건씩
    assert replay(events, store, batch=1000) == (len(events) - 100, 100)
    assert api.posts == 100 + -(-len(events) // 1000)
    saved = store.read(events[0]["run_id"])
    assert saved == events and daily_report(saved, lots) == daily_report(events, lots)
    n = len(api.equipment)
    ApiStore(api, events, log=lambda _: None)
    assert len(api.equipment) == n                                                 # 이미 있는 설비는 다시 등록하지 않는다
