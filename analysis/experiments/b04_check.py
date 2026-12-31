"""B04: 저장 API에 넣은 이벤트가 기대값과 맞는지 API에서 다시 읽어 확인한다. 하나라도 다르면 종료 코드 1.

실행 (저장소 루트에서, API가 켜져 있을 때):
  python analysis/experiments/b04_check.py handoff1   # 공동 인계 1의 44행을 두 번 보낸다
  python analysis/experiments/b04_check.py phases     # A03 고장 5건과 하위 구간을 보낸다
  python analysis/experiments/b04_check.py run        # a07_replay.py --api로 넣은 14일 실행을 읽어 대조한다 (읽기만)
환경 변수는 pipeline/client.py와 같다. 여러 번 실행해도 새로 저장되는 것은 없다.
"""
from __future__ import annotations

import csv
import sys
from itertools import groupby
from pathlib import Path

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from experiments.a07_replay import ApiStore, daily_report, scenario  # noqa: E402
from experiments.handoff1_events import FIELDS  # noqa: E402
from params import load_params  # noqa: E402
from pipeline.client import Credentials, FactoryOpsClient  # noqa: E402
from pipeline.transform import parse_time  # noqa: E402

FAILED = []


def show(name: str, expected, got, tolerance: float = 0) -> None:
    ok = abs(expected - got) <= tolerance if tolerance else expected == got
    print(f"{'일치' if ok else '다름'} | {name} | 기대 {expected} | 관측 {got}")
    if not ok:
        FAILED.append(name)


def read_csv(path: str) -> list[dict]:
    with open(ANALYSIS / "output" / path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def handoff1(client: FactoryOpsClient) -> None:
    events = read_csv("handoff1/events.csv")
    store = ApiStore(client, events)
    print("1회차 (stored, duplicates):", store.send(events))
    show("2회차 (stored, duplicates)", (0, 44), store.send(events))
    saved = [e for run in ("normal", "failure", "alarm_hold") for e in store.read(run)]
    show("DB에 있는 이벤트", 43, len(saved))
    key = lambda e: (e["run_id"], e["event_id"])  # noqa: E731
    show("파일과 9개 값이 다른 이벤트", 0, sum(a != b for a, b in zip(sorted(events[:-1], key=key), sorted(saved, key=key))))


def phases(client: FactoryOpsClient) -> None:
    failures = [list(g) for _, g in groupby(read_csv("a03/phases_sample.csv"), key=lambda r: r["failure_id"])]
    events = []
    for rows in failures:
        first, last = rows[0], rows[-1]
        blank = dict.fromkeys(FIELDS, "") | {"run_id": "a03-seed1", "equipment_code": first["equipment_code"]}
        events += [blank | {"event_id": f"{first['failure_id']}-down", "occurred_at": first["started_at"], "event_type": "EquipmentDown",
                            "maintenance_kind": "Failure", "cause": first["cause"]},
                   blank | {"event_id": f"{first['failure_id']}-up", "occurred_at": last["ended_at"], "event_type": "EquipmentUp"}]
    print("고장 5건 (stored, duplicates):", ApiStore(client, events).send(events))
    ids = {e["code"]: e["id"] for e in client.get("/api/equipment")}
    fields = ("phase", "startedAt", "endedAt", "assumed")
    for rows in failures:
        code = rows[0]["equipment_code"]
        base = f"/api/equipment/{ids[code]}/failures"
        [record] = [r for r in client.get(base) if r["runId"] == "a03-seed1" and parse_time(r["startedAt"]) == parse_time(rows[0]["started_at"])]
        body = [dict(zip(fields, (r["phase"], r["started_at"], r["ended_at"], r["assumed"] == "True"))) for r in rows]
        path = f"{base}/{record['id']}/phases"
        if not client.get(path):
            client.post(path, {"phases": body})
        saved = client.get(path)
        name = f"{rows[0]['failure_id']} {code}"
        show(f"{name} 구간", [(r["phase"], True) for r in rows], [(s["phase"], s["assumed"]) for s in saved])
        show(f"{name} 구간 합과 고장 시간 (h)", record["durationHours"], sum(s["durationHours"] for s in saved), 1e-9)
        # duration_h는 초 단위로 자르기 전 값이라 구간마다 1초까지 다를 수 있다
        show(f"{name} duration_h와 1초 넘게 다른 구간", 0,
             sum(abs(float(r["duration_h"]) - s["durationHours"]) * 3600 > 1 for r, s in zip(rows, saved)))


def run(client: FactoryOpsClient) -> None:
    events, lots, fab = scenario(load_params())
    run_id, lo, hi = events[0]["run_id"], events[0]["occurred_at"], events[-1]["occurred_at"]
    saved = ApiStore(client, []).read(run_id)
    show("이벤트", len(events), len(saved))
    show("재생기와 순서·9개 값이 다른 이벤트", 0, sum(a != b for a, b in zip(events, saved)))
    report = daily_report(saved, lots)
    for name, expected, got in (
            ("투입", len(fab.lots), sum(r["released"] for r in report)),
            ("완료", sum(l.finish is not None and not l.scrapped for l in fab.lots), sum(r["completed"] for r in report)),
            ("폐기", sum(l.scrapped for l in fab.lots), sum(r["scrapped"] for r in report)),
            ("기말 재공", fab.wip, report[-1]["wip_end"])):
        show(name, expected, got)

    ids = {e["code"]: e["id"] for e in client.get("/api/equipment")}
    summary = client.get("/api/equipment/state-summary", **{"from": lo, "to": hi, "runId": run_id})["equipment"]
    hours_by_state = {e["code"]: e["hoursByState"] for e in summary}
    total = {}
    for row in read_csv("a07/downtime_by_equipment.csv"):
        code = row["equipment_code"]
        states = [s["state"] for s in client.get(f"/api/equipment/{ids[code]}/states") if s["runId"] == run_id]
        for label, col, path, state in (("고장", "failure", "failures", "UnscheduledDowntime"),
                                        ("PM", "pm", "preventive-maintenance", "ScheduledDowntime")):
            records = [r for r in client.get(f"/api/equipment/{ids[code]}/{path}") if r["runId"] == run_id]
            count, hours = int(row[f"{col}_count"]), float(row[f"{col}_h"])
            tolerance = count / 3600 + 5e-5        # 시작과 끝을 초 단위로 잘라 정지마다 1초까지, 표는 소수 넷째 자리까지
            for route, n, h in (("기록", len(records), sum(r["durationHours"] for r in records)),
                                ("E10", states.count(state), hours_by_state[code][state])):
                show(f"{code} {label} {route} 횟수", count, n)
                show(f"{code} {label} {route} 시간", hours, round(h, 4), tolerance)
                t = total.setdefault((label, route), [0, 0.0, 0.0])
                t[0], t[1], t[2] = t[0] + n, t[1] + hours, t[2] + h
    for (label, route), (n, expected, got) in total.items():
        show(f"{label} {route} 합계 ({n}회)", round(expected, 2), round(got, 2), 0.02)


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("handoff1", "phases", "run"):
        raise SystemExit(__doc__)
    globals()[sys.argv[1]](FactoryOpsClient(Credentials.from_env()))
    print("모두 일치" if not FAILED else f"다른 항목 {len(FAILED)}개: {FAILED}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
