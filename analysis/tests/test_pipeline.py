"""데이터 파이프라인: 네트워크·DB 없이 CSV 변환, API 클라이언트, 적재 멱등성, 지표 계산을 확인한다.

API는 메모리 안의 가짜 서버(FakeApi)로 대신한다. SQL Server가 필요한 시험은 test_pipeline_db.py에 있다.
"""
import json
import urllib.parse
from datetime import datetime, timezone

import math
import pandas as pd
import pytest

from pipeline.analyze_db import api_reliability_frames, api_state_frame, sql_reliability_frame, sql_state_frame
from pipeline.client import ApiError, Credentials, FactoryOpsClient
from pipeline.load_run import LoadConflict, load_run
from pipeline.metrics import (ALL, REL_COLS, compare, load_sim_frames, summarize_agreement, to_long,
                              truth_pareto, truth_reliability, truth_state)
from pipeline.transform import chunks, iso_z, maintenance_records, parse_time, prepare, state_events

# ---- 고정 입력 (손으로 답을 알 수 있는 작은 run: 이틀, 설비 3대) ----
STATE_CSV = """tool_id,group,state,start_time,end_time,duration_h
Photo-01,Photo,Standby,2026-01-01T00:00:00,2026-01-01T02:00:00,2.0
Photo-01,Photo,Productive,2026-01-01T02:00:00,2026-01-01T10:00:00,8.0
Photo-01,Photo,UnscheduledDowntime,2026-01-01T10:00:00,2026-01-01T14:00:00,4.0
Photo-01,Photo,Productive,2026-01-01T14:00:00,2026-01-02T00:00:00,10.0
Photo-01,Photo,ScheduledDowntime,2026-01-02T00:00:00,2026-01-02T06:00:00,6.0
Photo-01,Photo,Standby,2026-01-02T06:00:00,2026-01-03T00:00:00,18.0
Photo-02,Photo,Productive,2026-01-01T00:00:00,2026-01-02T12:00:00,36.0
Photo-02,Photo,UnscheduledDowntime,2026-01-02T12:00:00,2026-01-02T13:00:00,1.0
Photo-02,Photo,Standby,2026-01-02T13:00:00,2026-01-02T13:00:00,0.0001
Photo-02,Photo,UnscheduledDowntime,2026-01-02T13:00:00,2026-01-02T15:00:00,2.0
Photo-02,Photo,Productive,2026-01-02T15:00:00,2026-01-03T00:00:00,9.0
Clean-01,Clean,Standby,2026-01-01T00:00:00,2026-01-03T00:00:00,48.0
"""
MAINT_CSV = """tool_id,group,kind,cause,pm_name,start_time,end_time,duration_h
Photo-01,Photo,Failure,Vacuum,,2026-01-01T10:00:00,2026-01-01T14:00:00,4.0
Photo-01,Photo,PreventiveMaintenance,,weekly,2026-01-02T00:00:00,2026-01-02T06:00:00,6.0
Photo-02,Photo,Failure,Vacuum,,2026-01-02T12:00:00,2026-01-02T13:00:00,1.0
Photo-02,Photo,Failure,Electrical,,2026-01-02T13:00:00,2026-01-02T15:00:00,2.0
"""
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2026, 1, 3, tzinfo=timezone.utc)


@pytest.fixture
def run_dir(tmp_path):
    (tmp_path / "e10_state_log.csv").write_text(STATE_CSV, encoding="utf-8")
    (tmp_path / "maintenance_log.csv").write_text(MAINT_CSV, encoding="utf-8")
    return tmp_path


def rows(text):
    import csv
    import io
    return list(csv.DictReader(io.StringIO(text)))


# ---- CSV → 기록 ----

def test_intervals_become_state_start_events():
    skipped = {}
    ev = state_events(rows(STATE_CSV), skipped)
    photo2 = [e for e in ev if e["equipmentCode"] == "PHOTO-02"]
    # 길이 0인 Standby를 버리면 고장 두 건이 이어지므로 상태 변경은 하나만 남는다
    assert [(e["state"], e["startedAt"]) for e in photo2] == [
        ("Productive", "2026-01-01T00:00:00Z"),
        ("UnscheduledDowntime", "2026-01-02T12:00:00Z"),
        ("Productive", "2026-01-02T15:00:00Z"),
    ]
    assert skipped == {"zero_length_state": 1, "merged_same_state": 1}
    assert len(ev) == 6 + 3 + 1
    assert {e["equipmentCode"] for e in ev} == {"PHOTO-01", "PHOTO-02", "CLEAN-01"}


def test_gap_between_intervals_is_an_error():
    bad = rows(STATE_CSV.replace("Photo-01,Photo,Productive,2026-01-01T02:00:00", "Photo-01,Photo,Productive,2026-01-01T03:00:00"))
    with pytest.raises(ValueError, match="이어지지 않음"):
        state_events(bad)


def test_maintenance_records_keep_cause_and_pm_name():
    skipped = {}
    extra = MAINT_CSV + "Clean-01,Clean,Failure,Other,,2026-01-01T05:00:00,2026-01-01T05:00:00,0.0\n"
    recs = maintenance_records(rows(extra), skipped)
    assert skipped == {"zero_length_maintenance": 1}
    assert recs[0] == {"equipmentCode": "PHOTO-01", "kind": "Failure", "startedAt": "2026-01-01T10:00:00Z",
                       "endedAt": "2026-01-01T14:00:00Z", "cause": "Vacuum"}
    assert recs[1]["note"] == "PM weekly" and "cause" not in recs[1]
    with pytest.raises(ValueError, match="원인"):
        maintenance_records(rows(MAINT_CSV.replace("Vacuum", "", 1)))


def test_prepare_maps_equipment_and_window(run_dir):
    p = prepare(run_dir)
    assert [(e.code, e.name, e.type, e.bay) for e in p.equipment] == [
        ("CLEAN-01", "Clean-01", "Clean", "CLEAN"), ("PHOTO-01", "Photo-01", "Photo", "PHOTO"),
        ("PHOTO-02", "Photo-02", "Photo", "PHOTO")]
    assert (p.window_from, p.window_to) == (T0, T1)


def test_times_without_offset_are_utc():
    assert iso_z(parse_time("2026-01-01T09:00:00+09:00")) == "2026-01-01T00:00:00Z"
    assert iso_z(parse_time("2026-01-01T00:00:00")) == "2026-01-01T00:00:00Z"


def test_chunks_never_exceed_api_limit():
    parts = list(chunks(list(range(12001))))
    assert [len(x) for x in parts] == [5000, 5000, 2001]
    with pytest.raises(ValueError):
        list(chunks([1], 5001))


def test_real_simulation_log_converts_without_gaps(tmp_path):
    from params import load_params
    from sim import SimConfig, simulate, write_state_log

    _, fab = simulate(load_params(), SimConfig(warmup_h=0, run_h=72, seed=3, log_states=True))
    write_state_log(fab, tmp_path / "e10_state_log.csv")
    p = prepare(tmp_path)
    assert len(p.equipment) == sum(len(g.tools) for g in fab.groups.values())
    assert len(p.states) > len(p.equipment)
    keys = [(r["equipmentCode"], r["startedAt"]) for r in p.states]
    assert len(keys) == len(set(keys))   # 같은 설비·시각 기록이 두 번 나오지 않는다 (API 409 방지)


# ---- 가짜 API ----

class FakeApi:
    """FactoryOps API의 필요한 부분만 흉내 낸다. token_ttl 요청마다 토큰이 만료된다."""

    def __init__(self, token_ttl=10_000):
        self.equipment = []
        self.states, self.maint = [], []
        self.calls = []
        self.token_ttl, self.token, self.uses = token_ttl, None, 0
        self.fail_import_at = None

    def __call__(self, method, url, headers, body):
        u = urllib.parse.urlparse(url)
        path, q = u.path, dict(urllib.parse.parse_qsl(u.query))
        data = json.loads(body) if body else None
        self.calls.append((method, path))
        if path == "/api/auth/login":
            if data != {"userName": "admin", "password": "pw"}:
                return 401, b""
            self.token, self.uses = f"tok{len(self.calls)}", 0
            return 200, json.dumps({"tokenType": "Bearer", "accessToken": self.token}).encode()
        if headers.get("Authorization") != f"Bearer {self.token}" or self.uses >= self.token_ttl:
            return 401, b""
        self.uses += 1
        if path == "/api/equipment" and method == "GET":
            return self._ok(self.equipment)
        if path == "/api/equipment" and method == "POST":
            item = {"id": len(self.equipment) + 1, **data, "code": data["code"].upper(), "bay": data["bay"].upper()}
            self.equipment.append(item)
            return 201, json.dumps(item).encode()
        if path.startswith("/api/imports/"):
            if len(data["records"]) > 5000:
                return 400, b'{"title":"too many"}'
            if self.fail_import_at is not None and len(self.states) + len(self.maint) >= self.fail_import_at:
                return 500, b'{"title":"boom"}'
            store = self.states if path.endswith("equipment-states") else self.maint
            existing = {(r["equipmentCode"], r["startedAt"]) for r in store}
            if any((r["equipmentCode"], r["startedAt"]) in existing for r in data["records"]):
                return 409, b'{"title":"duplicate"}'
            store += [{**r, "source": data["source"], "runId": data["runId"]} for r in data["records"]]
            return 200, json.dumps({"imported": len(data["records"])}).encode()
        parts = path.split("/")   # /api/equipment/{id}/{kind}
        if len(parts) == 5 and method == "GET":
            code = next(e["code"] for e in self.equipment if e["id"] == int(parts[3]))
            lo, hi = parse_time(q["from"]), parse_time(q["to"])
            if parts[4] == "states":
                src = self.states
            else:
                kind = "Failure" if parts[4] == "failures" else "PreventiveMaintenance"
                src = [r for r in self.maint if r["kind"] == kind]
            out = [{**r, "startedAt": r["startedAt"].replace("Z", "+00:00")} for r in src
                   if r["equipmentCode"] == code and lo <= parse_time(r["startedAt"]) < hi]
            return self._ok(out)
        return 404, b""

    @staticmethod
    def _ok(obj):
        return 200, json.dumps(obj).encode()


def client_for(api):
    return FactoryOpsClient(Credentials("http://fake", "admin", "pw"), transport=api)


def test_client_relogs_in_once_on_401():
    api = FakeApi(token_ttl=2)
    c = client_for(api)
    for _ in range(5):
        c.get("/api/equipment")
    assert c.logins == 3        # 처음 1번 + 두 요청마다 만료


def test_client_error_has_problem_title_but_not_password():
    c = FactoryOpsClient(Credentials("http://fake", "admin", "wrong"), transport=FakeApi())
    with pytest.raises(ApiError) as e:
        c.get("/api/equipment")
    assert e.value.status == 401 and "wrong" not in str(e.value)
    assert "wrong" not in repr(Credentials("http://fake", "admin", "wrong"))


def test_load_run_creates_equipment_and_imports_in_chunks(run_dir):
    api = FakeApi()
    s = load_run(client_for(api), run_dir, "fixture-1", chunk=4, log=lambda *_: None)
    assert [(e["code"], e["type"], e["bay"]) for e in api.equipment] == [
        ("CLEAN-01", "Clean", "CLEAN"), ("PHOTO-01", "Photo", "PHOTO"), ("PHOTO-02", "Photo", "PHOTO")]
    assert (s["states_imported"], s["maintenance_imported"]) == (10, 4)
    assert sum(1 for m, p in api.calls if p == "/api/imports/equipment-states") == 3   # 4 + 4 + 2
    assert {r["source"] for r in api.states + api.maint} == {"Simulation"}
    assert {r["runId"] for r in api.states} == {"fixture-1"}


def test_load_run_is_idempotent_and_resumes(run_dir):
    api = FakeApi()
    api.fail_import_at = 4               # 첫 묶음(4건) 뒤 서버 오류로 끊긴다
    with pytest.raises(ApiError):
        load_run(client_for(api), run_dir, "r1", chunk=4, log=lambda *_: None)
    assert len(api.states) == 4
    api.fail_import_at = None
    s = load_run(client_for(api), run_dir, "r1", chunk=4, log=lambda *_: None)
    assert (s["states_imported"], s["maintenance_imported"]) == (6, 4)
    again = load_run(client_for(api), run_dir, "r1", chunk=4, log=lambda *_: None)
    assert (again["states_imported"], again["maintenance_imported"]) == (0, 0)
    assert len(api.states) == 10 and len(api.equipment) == 3


def test_load_run_refuses_to_mix_with_other_data(run_dir):
    api = FakeApi()
    load_run(client_for(api), run_dir, "r1", log=lambda *_: None)
    with pytest.raises(LoadConflict, match="다른 출처"):
        load_run(client_for(api), run_dir, "r2", log=lambda *_: None)


def test_load_run_refuses_equipment_in_other_group(run_dir):
    api = FakeApi()
    api.equipment.append({"id": 1, "code": "PHOTO-01", "type": "Etch", "bay": "ETCH"})
    with pytest.raises(LoadConflict, match="Etch"):
        load_run(client_for(api), run_dir, "r1", log=lambda *_: None)


# ---- 지표 (손계산) ----

def test_truth_state_hours_and_ratios(run_dir):
    s, _ = load_sim_frames(run_dir)
    st = truth_state(s, T0, T1)
    p1 = st.loc[("Photo", "PHOTO-01")]
    assert p1["hours_Productive"] == pytest.approx(18) and p1["hours_Standby"] == pytest.approx(20)
    # E10 정의 (API와 같음): 운영 시간 = 전체 − NonScheduled = 48h
    assert p1["availability"] == pytest.approx(38 / 48) and p1["utilization"] == pytest.approx(18 / 48)
    assert p1["utilization_uptime"] == pytest.approx(18 / 38)   # sim.py의 가동률 (가용 시간 대비)
    grp = st.loc[("Photo", ALL)]
    assert grp["total_h"] == pytest.approx(96)
    assert grp["hours_UnscheduledDowntime"] == pytest.approx(4 + 3)
    assert grp["utilization"] == pytest.approx((18 + 45) / 96)
    assert grp["utilization_uptime"] == pytest.approx((18 + 45) / (18 + 45 + 20))
    # 기간을 자르면 경계에서 잘린다
    half = truth_state(s, T0, datetime(2026, 1, 1, 12, tzinfo=timezone.utc))
    assert half.loc[("Photo", "PHOTO-01"), "hours_UnscheduledDowntime"] == pytest.approx(2)


def test_truth_reliability_matches_readme_definition(run_dir):
    s, m = load_sim_frames(run_dir)
    r = truth_reliability(s, m, T0, T1)
    p2 = r.loc[("Photo", "PHOTO-02")]
    assert p2["failure_count"] == 2 and p2["repair_h"] == pytest.approx(3)
    assert p2["mtbf_h"] == pytest.approx((48 - 3) / 2) and p2["mttr_h"] == pytest.approx(1.5)
    grp = r.loc[("Photo", ALL)]
    assert grp["period_h"] == pytest.approx(96) and grp["pm_h"] == pytest.approx(6)
    assert grp["mtbf_h"] == pytest.approx((96 - 7 - 6) / 3)    # 더한 뒤 나눈다
    assert math.isnan(r.loc[("Clean", "CLEAN-01"), "mtbf_h"])   # 고장 0건
    # 기간 전에 시작한 고장은 세지 않고 기간 안의 정지 시간만 남는다
    late = truth_reliability(s, m, datetime(2026, 1, 1, 12, tzinfo=timezone.utc), T1)
    assert late.loc[("Photo", "PHOTO-01"), "failure_count"] == 0
    assert late.loc[("Photo", "PHOTO-01"), "failure_downtime_h"] == pytest.approx(2)


def test_truth_pareto_sorted_by_hours_with_cumulative_share(run_dir):
    _, m = load_sim_frames(run_dir)
    p = truth_pareto(m, T0, T1).loc["ALL"]
    assert list(p.index) == ["PM", "Vacuum", "Electrical"]
    assert p["count"].tolist() == [1, 2, 1] and p["hours"].tolist() == [6, 5, 2]
    assert p["cum_share"].iloc[-1] == pytest.approx(1.0)


def test_compare_flags_disagreement_and_skips_missing(run_dir):
    s, m = load_sim_frames(run_dir)
    truth = truth_reliability(s, m, T0, T1)
    other = truth.copy()
    other.loc[("Photo", "PHOTO-02"), "failure_count"] = 3
    other = other.drop(index=("Clean", ALL))
    cmp = compare(to_long(truth, "reliability", REL_COLS), {"x": to_long(other, "reliability", REL_COLS)})
    summ = summarize_agreement(cmp, ["x"]).set_index("metric")
    assert summ.loc["failure_count", "x_agree"] == "NO"
    assert summ.loc["repair_h", "x_agree"] == "yes"
    assert summ.loc["mtbf_h", "x_agree"] == "NO"           # 건수가 바뀌면 MTBF도 다르다
    assert summ.loc["pm_h", "x_compared"] == len(truth) - 1  # 없는 행은 비교하지 않음


# ---- SQL·API 결과 → 같은 모양의 표 ----

def test_sql_rows_map_to_metric_frames(run_dir):
    s, m = load_sim_frames(run_dir)
    st = truth_state(s, T0, T1)
    sql = pd.DataFrame([{
        "EquipmentGroup": g, "EquipmentCode": None if c == ALL else c, "EquipmentCount": 1,
        **{f"{k[6:]}Hours": v for k, v in r.items() if k.startswith("hours_")},
        "TotalHours": r["total_h"], "Availability": r["availability"], "Utilization": r["utilization"],
        "UtilizationOfUptime": r["utilization_uptime"]}
        for (g, c), r in st.iterrows()])
    pd.testing.assert_frame_equal(sql_state_frame(sql)[st.columns], st, check_dtype=False)

    rel = truth_reliability(s, m, T0, T1)
    sqlr = pd.DataFrame([{"EquipmentGroup": g, "EquipmentCode": None if c == ALL else c,
                          "PeriodHours": r["period_h"], "FailureDowntimeHours": r["failure_downtime_h"],
                          "PmHours": r["pm_h"], "OperatingHours": r["operating_h"], "FailureCount": r["failure_count"],
                          "RepairHours": r["repair_h"], "MtbfHours": r["mtbf_h"], "MttrHours": r["mttr_h"]}
                         for (g, c), r in rel.iterrows()])
    pd.testing.assert_frame_equal(sql_reliability_frame(sqlr)[rel.columns], rel, check_dtype=False)


def test_api_responses_map_to_metric_frames():
    resp = {"periodHours": 48.0, "operatingHours": 45.0, "failureDowntimeHours": 3.0, "pmHours": 0.0,
            "failureCount": 2, "repairHours": 3.0, "mtbfHours": 22.5, "mttrHours": 1.5,
            "failuresByCause": [{"cause": "Vacuum", "failureCount": 1, "repairHours": 1.0}]}
    rel, pareto = api_reliability_frames({("Photo", "PHOTO-02"): resp}, {"Photo": resp})
    assert rel.loc[("Photo", ALL), "mtbf_h"] == 22.5 and rel.loc[("Photo", "PHOTO-02"), "failure_count"] == 2
    assert pareto.loc[("Photo", "Vacuum"), "hours"] == 1.0
    # 실제 응답 모양: {"equipment": [{"code", "type", "hoursByState": {...}, "availability", "utilization", ...}]}
    st = api_state_frame([
        {"code": "PHOTO-02", "type": "Photo", "availability": 0.9375, "utilization": 0.9375,
         "hoursByState": {"Productive": 45.0, "UnscheduledDowntime": 3.0}},
        {"code": "PHOTO-01", "type": "Photo", "availability": 0.5, "utilization": 0.25,
         "hoursByState": {"Productive": 12.0, "Standby": 12.0, "ScheduledDowntime": 24.0}}])
    assert st.loc[("Photo", "PHOTO-02"), "hours_Productive"] == 45.0
    assert st.loc[("Photo", "PHOTO-02"), "hours_Standby"] == 0.0
    assert st.loc[("Photo", "PHOTO-01"), "utilization"] == 0.25          # 설비 행은 API 값 그대로
    assert st.loc[("Photo", ALL), "utilization"] == pytest.approx(57 / 96)  # 그룹 행은 API 시간을 더해 계산
    assert "utilization_uptime" not in st.columns
