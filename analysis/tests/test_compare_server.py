"""B08 화면 서버: 정상 실행, 입력 거부와 이전 결과 보존, 경로·Host·Content-Type 거부, 동시 실행 거부."""
import csv
import http.client
import io
import json
import threading
import time

import pytest

import compare_server as cs

SHORT = dict(seeds=[1, 2], conditions={"quality": True, "warmup_h": 48, "run_h": 120})
GOOD = {"key": "groups.Photo.tools", "old": 4, "new": 5, "load": 22, "reason": "<b>대기 줄이기</b>"}


@pytest.fixture
def server(tmp_path):
    s = cs.CompareServer(0, tmp_path / "compare", **SHORT)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def call(server, path, body=None, raw=None, **headers):
    con = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    data = raw if raw is not None else None if body is None else json.dumps(body)
    head = {"Content-Type": "application/json"} if data is not None else {}
    con.request("GET" if data is None else "POST", path, data, head | {k.replace("_", "-"): v for k, v in headers.items()})
    r = con.getresponse()
    content = r.read()
    con.close()
    return r.status, json.loads(content) if "json" in r.headers["Content-Type"] else content.decode()


def finish(server):
    for _ in range(600):
        state = call(server, "/api/state")[1]
        if state["job"]["status"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError("끝나지 않음")


def test_run_result_matches_files_and_survives_rejection_failure_and_restart(server, monkeypatch):
    assert call(server, "/api/runs", GOOD)[0] == 202
    state = finish(server)
    assert state["job"]["status"] == "done"
    run = f"/api/runs/{state['latest']}"
    shown = call(server, run)[1]
    assert shown["run"]["reason"] == GOOD["reason"]

    rows = list(csv.DictReader(io.StringIO(call(server, run + "/daily_results.csv")[1])))
    for role, rid in (("baseline", shown["change"]["baseline_run_id"]), ("candidate", shown["change"]["run_id"])):
        for k in cs.SERIES:
            day3 = [float(r[k]) for r in rows if r["run_id"] == rid and r["day"] == "3"]
            assert len(day3) == 2 and shown["daily"][role][k][2] == pytest.approx(sum(day3) / 2)

    assert call(server, "/api/runs", GOOD | {"new": 0})[0] == 400
    assert call(server, run)[1] == shown

    monkeypatch.setattr(cs.a08, "compare", lambda *a, **k: 1 / 0)
    assert call(server, "/api/runs", GOOD)[0] == 202
    state = finish(server)
    assert state["job"]["problem"]["code"] == "run_failed" and state["job"]["request"] == GOOD
    assert f"/api/runs/{state['latest']}" == run and call(server, run)[1] == shown
    assert cs.CompareServer.runs(server) == [state["latest"]]      # 다시 켜도 폴더에서 찾는다


@pytest.mark.parametrize("change,code,key", [
    ({"new": 0}, "out_of_range", "groups.Photo.tools"),
    ({"new": 10 ** 400}, "out_of_range", "groups.Photo.tools"),
    ({"new": None}, "wrong_type", "groups.Photo.tools"),
    ({"new": "5"}, "wrong_type", "groups.Photo.tools"),
    ({"old": 3}, "old_value_mismatch", "groups.Photo.tools"),
    ({"key": "groups.Clean.batch.min_lots", "old": 3, "new": 5}, "out_of_range", "groups.Clean.batch.min_lots"),
    ({"key": "groups.Etch.tools"}, "unknown_key", "groups.Etch.tools"),
    ({"key": ["groups.Photo.tools"]}, "wrong_type", "key"),
    ({"load": 0}, "out_of_range", "release.lots_per_day"),
    ({"load": float("nan")}, "out_of_range", "release.lots_per_day"),
    ({"load": True}, "wrong_type", "release.lots_per_day"),
    ({"reason": "  "}, "out_of_range", "reason"),
    ({"reason": "가" * 501}, "out_of_range", "reason"),
    ({"reason": 1}, "wrong_type", "reason"),
])
def test_bad_input_is_rejected_before_running(server, change, code, key):
    status, problem = call(server, "/api/runs", GOOD | change)
    assert (status, problem["code"], problem["key"]) == (400, code, key)
    assert server.job == {"status": "idle"} and not server.root.exists()


def test_only_known_run_and_file_can_be_downloaded(server):
    folder = server.root / "known"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text("{}")
    (folder / "other.txt").write_text("secret")
    (server.root.parent / "run.json").write_text("secret")
    (server.root / "half").mkdir()
    (server.root / "half" / "summary.csv").write_text("unfinished")
    assert call(server, "/api/runs/known/run.json")[0] == 200
    for path in ("known/other.txt", "known/../known/run.json", "../run.json", "%2e%2e/run.json", "..%5crun.json",
                 "..\\run.json", "known/..%2f..%2frun.json", "half/summary.csv", "./run.json", "/run.json"):
        assert call(server, "/api/runs/" + path)[0] == 404, path


def test_foreign_host_and_non_json_or_large_requests_are_rejected(server):
    assert server.server_address[0] == "127.0.0.1"
    for host in ("evil.example", f"evil.example:{server.server_port}", "127.0.0.1"):
        assert call(server, "/api/state", Host=host)[0] == 403
        assert call(server, "/api/runs", GOOD, Host=host)[0] == 403
    for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
        assert call(server, "/api/runs", GOOD, Content_Type=kind)[0] == 415
    assert call(server, "/api/runs", raw="", Content_Length="10001")[0] == 413
    assert call(server, "/api/runs", raw="", Content_Length="-1")[0] == 411
    assert call(server, "/api/runs", raw="{")[0] == 400
    assert call(server, "/api/runs", raw="[" * 9000)[0] == 400
    assert server.job == {"status": "idle"}


def test_second_run_is_refused_while_one_is_running(server, monkeypatch):
    release, original = threading.Event(), cs.a08.compare
    monkeypatch.setattr(cs.a08, "compare", lambda *a, **k: (release.wait(10), original(*a, **k))[1])
    assert call(server, "/api/runs", GOOD)[0] == 202
    status, problem = call(server, "/api/runs", GOOD | {"new": 6})
    release.set()
    assert (status, problem["code"]) == (409, "already_running")
    state = finish(server)
    assert state["job"]["request"]["new"] == 5 and len(server.runs()) == 1
