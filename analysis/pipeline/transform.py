"""시뮬레이션 CSV를 FactoryOps 대량 가져오기 레코드로 바꾼다 (네트워크 없음).

시뮬레이션 시각(`2026-01-01T00:00:00`, 오프셋 없음)은 UTC로 보고 `Z`를 붙인다.

e10_state_log.csv는 "구간"(start~end)이고 FactoryOps는 "이 시각부터 이 상태" 기록이므로,
설비마다 구간의 시작 시각만 상태 변경 기록으로 보낸다. 마지막 구간의 끝은 저장하지 않으므로
분석할 때 기간 끝(`to`)을 run 끝 시각으로 준다.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

STATE_LOG = "e10_state_log.csv"
MAINT_LOG = "maintenance_log.csv"

E10_STATES = ("Productive", "Standby", "Engineering", "ScheduledDowntime", "UnscheduledDowntime", "NonScheduled")
GROUPS = ("Clean", "Deposition", "Photo", "Etch", "Metrology")
KINDS = ("Failure", "PreventiveMaintenance")
CAUSES = ("Mechanical", "Electrical", "Vacuum", "Process", "Transfer", "Software", "Other")
MAX_CHUNK = 5000


def parse_time(text: str) -> datetime:
    """ISO 8601. 오프셋이 없으면 UTC로 본다."""
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def iso_z(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + (
        f".{t.microsecond:06d}".rstrip("0") if t.microsecond else "") + "Z"


def equipment_code(tool_id: str) -> str:
    """API는 코드를 대문자로 저장한다 (Photo-01 → PHOTO-01)."""
    return tool_id.strip().upper()


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@dataclass
class Equipment:
    code: str
    name: str
    type: str
    bay: str

    def body(self) -> dict:
        return {"code": self.code, "name": self.name, "type": self.type, "bay": self.bay}


@dataclass
class Prepared:
    equipment: list[Equipment]
    states: list[dict]               # {"equipmentCode", "state", "startedAt"}
    maintenance: list[dict]          # {"equipmentCode", "kind", "cause"?, "startedAt", "endedAt", "note"?}
    window_from: datetime
    window_to: datetime
    skipped: dict = field(default_factory=dict)   # 이유 → 건수


def equipment_from_logs(*row_lists: list[dict]) -> list[Equipment]:
    """설비 코드 = tool_id, 그룹 = group, 베이 = group 대문자 (issue #12 규약)."""
    seen: dict[str, Equipment] = {}
    for rows in row_lists:
        for r in rows:
            group = r["group"]
            if group not in GROUPS:
                raise ValueError(f"알 수 없는 설비 그룹: {group!r} ({r['tool_id']})")
            code = equipment_code(r["tool_id"])
            eq = seen.setdefault(code, Equipment(code, r["tool_id"], group, group.upper()))
            if eq.type != group:
                raise ValueError(f"{code}가 두 그룹({eq.type}, {group})에 나온다")
    return sorted(seen.values(), key=lambda e: e.code)


def state_events(rows: list[dict], skipped: dict | None = None) -> list[dict]:
    """설비별 상태 구간 → 상태 시작 기록.

    - 초 단위 반올림으로 길이가 0이 된 구간은 버린다 (같은 시각 기록 두 개는 API가 409로 거절).
    - 버린 뒤 앞 구간과 상태가 같으면 기록하지 않는다 (상태가 바뀌지 않았으므로).
    - 구간 사이에 빈틈이나 겹침이 있으면 상태 시간이 틀어지므로 오류로 멈춘다.
    """
    skipped = {} if skipped is None else skipped
    by_tool: dict[str, list[tuple[datetime, datetime, str]]] = {}
    for r in rows:
        if r["state"] not in E10_STATES:
            raise ValueError(f"알 수 없는 E10 상태: {r['state']!r}")
        by_tool.setdefault(equipment_code(r["tool_id"]), []).append(
            (parse_time(r["start_time"]), parse_time(r["end_time"]), r["state"]))
    out = []
    for code in sorted(by_tool):
        prev_end, prev_state = None, None
        for start, end, state in sorted(by_tool[code], key=lambda x: (x[0], x[1])):
            if end < start:
                raise ValueError(f"{code}: 끝 시각이 시작보다 빠름 ({iso_z(start)})")
            if end == start:
                skipped["zero_length_state"] = skipped.get("zero_length_state", 0) + 1
                continue
            if prev_end is not None and start != prev_end:
                raise ValueError(f"{code}: 상태 구간이 이어지지 않음 ({iso_z(prev_end)} → {iso_z(start)})")
            if state != prev_state:
                out.append({"equipmentCode": code, "state": state, "startedAt": iso_z(start)})
            else:
                skipped["merged_same_state"] = skipped.get("merged_same_state", 0) + 1
            prev_end, prev_state = end, state
    return out


def maintenance_records(rows: list[dict], skipped: dict | None = None) -> list[dict]:
    skipped = {} if skipped is None else skipped
    out = []
    for r in rows:
        kind = r["kind"]
        if kind not in KINDS:
            raise ValueError(f"알 수 없는 kind: {kind!r}")
        start, end = parse_time(r["start_time"]), parse_time(r["end_time"])
        if end <= start:
            # 수리 시간이 0.5초 미만이면 초 단위 반올림으로 길이가 0이 된다. API는 거절하므로 뺀다.
            skipped["zero_length_maintenance"] = skipped.get("zero_length_maintenance", 0) + 1
            continue
        rec = {"equipmentCode": equipment_code(r["tool_id"]), "kind": kind,
               "startedAt": iso_z(start), "endedAt": iso_z(end)}
        if kind == "Failure":
            cause = r.get("cause") or ""
            if cause not in CAUSES:
                raise ValueError(f"고장 원인이 없거나 알 수 없음: {cause!r}")
            rec["cause"] = cause
        elif r.get("pm_name"):
            rec["note"] = f"PM {r['pm_name']}"
        out.append(rec)
    out.sort(key=lambda x: (x["equipmentCode"], x["startedAt"]))
    return out


def prepare(run_dir: Path) -> Prepared:
    run_dir = Path(run_dir)
    srows = read_csv(run_dir / STATE_LOG)
    mpath = run_dir / MAINT_LOG
    mrows = read_csv(mpath) if mpath.exists() else []
    if not srows:
        raise ValueError(f"{run_dir / STATE_LOG}에 행이 없다")
    skipped: dict = {}
    eq = equipment_from_logs(srows, mrows)
    st = state_events(srows, skipped)
    mt = maintenance_records(mrows, skipped)
    w0 = min(parse_time(r["start_time"]) for r in srows)
    w1 = max(parse_time(r["end_time"]) for r in srows)
    return Prepared(eq, st, mt, w0, w1, skipped)


def chunks(records: list, size: int = MAX_CHUNK):
    if not 1 <= size <= MAX_CHUNK:
        raise ValueError(f"chunk 크기는 1~{MAX_CHUNK}")
    for i in range(0, len(records), size):
        yield records[i:i + size]
