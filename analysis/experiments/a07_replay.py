"""A07: 이벤트를 시간 순서대로 (가속) 재생해 저장하고, 저장된 이벤트로 일일 보고를 만든다.

실행 (저장소 루트에서):
  python analysis/experiments/a07_replay.py                  # 14일 시나리오 만들기 → 재생 → 보고
  python analysis/experiments/a07_replay.py --speed 86400    # 1초에 하루씩 재생
  python analysis/experiments/a07_replay.py --limit 500      # 500건에서 멈춤. 다시 실행하면 이어서 저장한다
  python analysis/experiments/a07_replay.py --api --batch 1000   # 로컬 파일 대신 API에 저장 (환경 변수는 pipeline/client.py)
결과: analysis/output/a07/ 의 events.csv, lots.csv, daily_report.csv (store.jsonl은 재생 저장소)

중복 규칙은 B_HANDOFF1.md: (run_id, event_id)가 같고 내용이 같으면 한 번만 저장, 다르면 요청 전체 거부.
보고는 저장된 이벤트로 만든다. 납기는 이벤트에 없어 lots.csv를 함께 읽는다.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from experiments.handoff1_events import FIELDS  # noqa: E402
from params import load_params  # noqa: E402
from pipeline.client import Credentials, FactoryOpsClient  # noqa: E402
from pipeline.load_run import ensure_equipment  # noqa: E402
from pipeline.transform import MAX_CHUNK, equipment_from_logs, iso_z, parse_time  # noqa: E402
from sim import FAILURE, SimConfig, lot_id, simulate  # noqa: E402

OUT = ANALYSIS / "output" / "a07"
DAYS = 14


def scenario(params: dict, days: int = DAYS, seed: int = 1):
    """시뮬레이션 기록 → (이벤트 행, 로트 보조 표, fab). 끝날 때 진행 중인 가공·정비는 기록에 없어 내보내지 않는다."""
    cfg = SimConfig(seed=seed, warmup_h=0, run_h=days * 24, quality=True, log_lots=True, log_maintenance=True)
    _, fab = simulate(params, cfg)
    layers = len(params["route"]["steps_per_layer"])

    def iso(m: float) -> str:
        return (cfg.start_time + timedelta(minutes=m)).isoformat(timespec="seconds") + "Z"

    items = []      # (분, 순서, 설비, 종류, 로트, 레시피, 보전 구분, 원인)
    for lot in fab.lots:
        items.append((lot.release, 2, "", "LotReleased", lot_id(lot), "", "", ""))
        if lot.finish is not None:
            items.append((lot.finish, 1, "", "LotScrapped" if lot.scrapped else "LotCompleted", lot_id(lot), "", "", ""))
    for lot, step, group, tool, _, start, end, _ in fab.lot_log:
        rec = f"R-{group.upper()}-L{step // layers + 1}"
        items.append((start, 3, tool, "TrackIn", lot_id(lot), rec, "", ""))
        items.append((end, 0, tool, "TrackOut", lot_id(lot), rec, "", ""))
    for tool, _, kind, cause, _, t0, t1 in fab.maintenance_log:
        items.append((t0, 5, tool, "EquipmentDown", "", "", kind, cause if kind == FAILURE else ""))
        items.append((t1, 4, tool, "EquipmentUp", "", "", "", ""))
    run = f"sim-s{seed}-d{days}"
    events = [dict(zip(FIELDS, (run, f"{run}-{i:05d}", iso(t), tool.upper(), kind, lot, rec, mk, cause)))
              for i, (t, _, tool, kind, lot, rec, mk, cause) in enumerate(sorted(items, key=lambda x: x[:2]), 1)]
    lots = [{"run_id": run, "lot_id": lot_id(l), "due_at": iso(l.due)} for l in fab.lots]
    return events, lots, fab


class Store:
    """API를 대신하는 저장소. B_HANDOFF1.md의 중복 규칙을 따른다."""

    def __init__(self, path: Path):
        self.path = path
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        self.rows = {(r["run_id"], r["event_id"]): r for r in map(json.loads, lines)}

    def send(self, batch: list[dict]) -> tuple[int, int]:
        """(저장 건수, 중복 건수). 내용이 다른 같은 키가 있으면 아무것도 저장하지 않는다."""
        new, dup = {}, 0
        for i, row in enumerate(batch):
            key = (row["run_id"], row["event_id"])
            old = self.rows.get(key, new.get(key))
            if old is None:
                new[key] = dict(row)
            elif old == row:
                dup += 1
            else:
                raise ValueError(f"행 {i}: {key} 내용이 다르다")
        if new:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in new.values())
            self.rows |= new
        return len(new), dup


class ApiStore:
    """저장 API(B04). 중복 규칙은 서버가 지킨다. 없는 설비는 먼저 등록한다."""

    def __init__(self, client: FactoryOpsClient, events: list[dict], log=print):
        self.client = client
        codes = sorted({e["equipment_code"] for e in events} - {""})
        tools = [{"tool_id": c.title(), "group": c.split("-")[0].title()} for c in codes]     # PHOTO-01 → Photo-01, Photo
        ensure_equipment(client, SimpleNamespace(equipment=equipment_from_logs(tools)), log)

    def send(self, batch: list[dict]) -> tuple[int, int]:
        records = [{_camel(k): v for k, v in row.items()} for row in batch]
        res = self.client.post("/api/imports/lot-events", {"records": records})
        return res["stored"], res["duplicates"]

    def read(self, run_id: str) -> list[dict]:
        """저장된 이벤트를 파일과 같은 형식으로 읽는다. 시각 순, 같은 시각은 저장 순."""
        rows, page = [], 1
        while True:
            res = self.client.get("/api/lot-events", runId=run_id, page=page, pageSize=1000)
            for r in res["items"]:
                rows.append({k: r[_camel(k)] or "" for k in FIELDS} | {"occurred_at": iso_z(parse_time(r["occurredAt"]))})
            if not res["items"] or len(rows) >= res["totalCount"]:
                return rows
            page += 1


def _camel(name: str) -> str:
    return re.sub(r"_(.)", lambda m: m[1].upper(), name)


def when(row: dict) -> datetime:
    return datetime.fromisoformat(row["occurred_at"].replace("Z", "+00:00"))


def replay(events: list[dict], store: Store | ApiStore, speed: float = 0.0, limit: int | None = None,
           sleep=time.sleep, batch: int = 1) -> tuple[int, int]:
    """시간 순서(같은 시각은 파일 순서)로 batch건씩 보낸다. speed는 실제 1초에 흐르는 모의 초 (0 = 기다리지 않음)."""
    stored = dup = 0
    prev = None
    rows = sorted(events, key=when)[:limit]
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        if speed > 0 and prev is not None:
            sleep((when(part[0]) - prev).total_seconds() / speed)
        prev = when(part[0])
        s, d = store.send(part)
        stored, dup = stored + s, dup + d
    return stored, dup


def daily_report(events: list[dict], lots: list[dict]) -> list[dict]:
    """저장된 이벤트 → run_id·일별 투입·완료·폐기·재공·보류·납기·설비 정지시간. 날짜는 UTC."""
    out = []
    for run in sorted({e["run_id"] for e in events}):
        rows = sorted((e for e in events if e["run_id"] == run), key=when)
        side = {l["lot_id"]: l for l in lots if l["run_id"] == run}
        first, last = when(rows[0]).date(), when(rows[-1]).date()
        days = [first + timedelta(n) for n in range((last - first).days + 1)]
        day = {d: dict(run_id=run, date=d.isoformat(), released=0, completed=0, scrapped=0, on_time=0, late=0,
                       holds=0, hold_releases=0, failure_down_h=0.0, pm_down_h=0.0) for d in days}
        down = {}
        for e in rows:
            d, kind = day[when(e).date()], e["event_type"]
            if kind == "LotReleased":
                d["released"] += 1
            elif kind == "LotCompleted":
                d["completed"] += 1
                if e["lot_id"] in side:
                    d["late" if e["occurred_at"] > side[e["lot_id"]]["due_at"] else "on_time"] += 1
            elif kind == "LotScrapped":
                d["scrapped"] += 1
            elif kind == "LotHold":
                d["holds"] += 1
            elif kind == "HoldReleased":
                d["hold_releases"] += 1
            elif kind == "EquipmentDown":
                down[e["equipment_code"]] = (when(e), e["maintenance_kind"])
            elif kind == "EquipmentUp" and e["equipment_code"] in down:
                t, mk = down.pop(e["equipment_code"])
                col = "failure_down_h" if mk == FAILURE else "pm_down_h"
                while t < when(e):                      # 자정을 넘는 정지는 날짜별로 나눈다
                    end = min(when(e), datetime.combine(t.date() + timedelta(1), datetime.min.time(), t.tzinfo))
                    day[t.date()][col] += (end - t).total_seconds() / 3600
                    t = end
        wip = held = 0
        for d in days:
            r = day[d]
            wip += r["released"] - r["completed"] - r["scrapped"]
            held += r["holds"] - r["hold_releases"]
            r["wip_end"], r["held_end"] = wip, held
            r["failure_down_h"], r["pm_down_h"] = round(r["failure_down_h"], 4), round(r["pm_down_h"], 4)
            out.append(r)
    return out


def _write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--speed", type=float, default=0.0)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--batch", type=int, default=1, help=f"한 번에 보낼 이벤트 수 (1~{MAX_CHUNK})")
    ap.add_argument("--api", action="store_true", help="로컬 파일 대신 FactoryOps API에 저장하고 API에서 읽어 보고한다")
    args = ap.parse_args()
    if not 1 <= args.batch <= MAX_CHUNK:
        ap.error(f"--batch는 1~{MAX_CHUNK}")
    events, lots, _ = scenario(load_params())
    OUT.mkdir(parents=True, exist_ok=True)
    _write(OUT / "events.csv", events)
    _write(OUT / "lots.csv", lots)
    store = ApiStore(FactoryOpsClient(Credentials.from_env()), events) if args.api else Store(OUT / "store.jsonl")
    stored, dup = replay(events, store, args.speed, args.limit, batch=args.batch)
    saved = store.read(events[0]["run_id"]) if args.api else list(store.rows.values())
    print(f"events {len(events)}, stored {stored}, duplicates {dup}, store {len(saved)}")
    report = daily_report(saved, lots)
    _write(OUT / "daily_report.csv", report)
    for r in report:
        print(" ".join(f"{k}={v}" for k, v in r.items() if k != "run_id"))


if __name__ == "__main__":
    main()
