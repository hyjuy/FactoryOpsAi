"""시뮬레이션 결과 폴더 하나를 FactoryOps에 적재한다.

실행 (저장소 루트에서):
    python analysis/pipeline/load_run.py <시뮬레이션 출력 폴더> --run-id <runId> [--chunk 5000] [--dry-run]

환경 변수: FACTORYOPS_API (기본 http://localhost:5080), FACTORYOPS_ADMIN_USERNAME, FACTORYOPS_ADMIN_PASSWORD

순서:
1. 설비 확인: 코드 = tool_id, 그룹 = group, 베이 = 그룹 대문자. 없으면 등록, 그룹이 다르면 멈춘다.
2. 이미 들어간 기록 확인 (멱등성): 설비마다 run 기간의 상태·고장·PM 기록을 조회해서
   - 같은 runId 기록은 (설비, 시작 시각)이 같으면 이미 적재된 것으로 보고 건너뛴다.
   - 다른 출처(수작업 또는 다른 runId) 기록이 같은 기간에 있으면 멈춘다. 섞이면 상태 시간과 MTBF가 틀어진다.
   그래서 같은 명령을 다시 실행해도 중복이 생기지 않고, 중간에 끊긴 적재는 남은 것만 이어서 넣는다.
3. 남은 기록을 5,000건 이하 묶음으로 대량 가져오기 API에 보낸다. 묶음 하나는 서버에서 한 트랜잭션이다.
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.client import ApiError, Credentials, FactoryOpsClient  # noqa: E402
from pipeline.transform import MAX_CHUNK, Prepared, chunks, iso_z, parse_time, prepare  # noqa: E402

SOURCE = "Simulation"
STATES_IMPORT = "/api/imports/equipment-states"
MAINT_IMPORT = "/api/imports/maintenance-records"


class LoadConflict(Exception):
    pass


def ensure_equipment(client: FactoryOpsClient, prepared: Prepared, log=print) -> dict[str, int]:
    """코드 → 설비 id. 없는 설비만 등록한다."""
    existing = {e["code"].upper(): e for e in client.get("/api/equipment")}
    ids = {}
    created = 0
    for eq in prepared.equipment:
        cur = existing.get(eq.code)
        if cur is None:
            cur = client.post("/api/equipment", eq.body())
            created += 1
        elif cur["type"] != eq.type:
            raise LoadConflict(f"설비 {eq.code}가 이미 {cur['type']} 그룹으로 등록되어 있다 (run은 {eq.type})")
        ids[eq.code] = cur["id"]
    log(f"설비: {len(ids)}대 (새로 등록 {created}대)")
    return ids


def _key(code: str, started: str) -> tuple[str, str]:
    return code, iso_z(parse_time(started))


def existing_keys(client: FactoryOpsClient, ids: dict[str, int], prepared: Prepared, run_id: str):
    """run 기간에 이미 있는 기록. (같은 runId 키 집합들, 다른 출처 기록 수)를 돌려준다."""
    lo = iso_z(prepared.window_from)
    hi = iso_z(prepared.window_to + timedelta(seconds=1))
    same_states, same_maint, foreign = set(), set(), []
    for code, eid in ids.items():
        for path, bucket in ((f"/api/equipment/{eid}/states", same_states),
                             (f"/api/equipment/{eid}/failures", same_maint),
                             (f"/api/equipment/{eid}/preventive-maintenance", same_maint)):
            for rec in client.get(path, **{"from": lo, "to": hi}):
                if rec.get("runId") == run_id and rec.get("source", SOURCE) == SOURCE:
                    bucket.add(_key(code, rec["startedAt"]))
                else:
                    foreign.append((code, path.rsplit("/", 1)[-1], rec.get("source"), rec.get("runId")))
    return same_states, same_maint, foreign


def import_records(client: FactoryOpsClient, path: str, run_id: str, records: list[dict], size: int, log=print) -> int:
    total = 0
    for i, part in enumerate(chunks(records, size), 1):
        try:
            res = client.post(path, {"source": SOURCE, "runId": run_id, "records": part})
        except ApiError as e:
            raise ApiError(e.status, "POST", path, f"묶음 {i} ({len(part)}건, 앞선 묶음은 저장됨): {e.detail}") from e
        n = int(res.get("imported", len(part))) if isinstance(res, dict) else len(part)
        total += n
        log(f"  {path} 묶음 {i}: {n}건")
    return total


def load_run(client: FactoryOpsClient, run_dir: Path, run_id: str, chunk: int = MAX_CHUNK, log=print) -> dict:
    prepared = prepare(run_dir)
    ids = ensure_equipment(client, prepared, log)
    same_states, same_maint, foreign = existing_keys(client, ids, prepared, run_id)
    if foreign:
        sample = ", ".join(f"{c} {k} source={s} runId={r}" for c, k, s, r in foreign[:3])
        raise LoadConflict(f"run 기간에 다른 출처 기록 {len(foreign)}건이 있어 멈춘다 (예: {sample}). "
                           "빈 DB나 겹치지 않는 기간을 쓴다.")
    states = [r for r in prepared.states if _key(r["equipmentCode"], r["startedAt"]) not in same_states]
    maint = [r for r in prepared.maintenance if _key(r["equipmentCode"], r["startedAt"]) not in same_maint]
    log(f"상태 기록: 전체 {len(prepared.states)}건, 이미 있음 {len(prepared.states) - len(states)}건, 적재 {len(states)}건")
    log(f"고장·PM 기록: 전체 {len(prepared.maintenance)}건, 이미 있음 {len(prepared.maintenance) - len(maint)}건, "
        f"적재 {len(maint)}건")
    n_states = import_records(client, STATES_IMPORT, run_id, states, chunk, log)
    n_maint = import_records(client, MAINT_IMPORT, run_id, maint, chunk, log)
    return {
        "run_id": run_id, "equipment": len(ids),
        "window_from": iso_z(prepared.window_from), "window_to": iso_z(prepared.window_to),
        "states_total": len(prepared.states), "states_imported": n_states,
        "maintenance_total": len(prepared.maintenance), "maintenance_imported": n_maint,
        "skipped": prepared.skipped,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="시뮬레이션 결과를 FactoryOps에 적재")
    ap.add_argument("run_dir", type=Path, help="e10_state_log.csv, maintenance_log.csv가 있는 폴더")
    ap.add_argument("--run-id", required=True, help="이 시뮬레이션 run의 식별자 (예: base-seed1)")
    ap.add_argument("--chunk", type=int, default=MAX_CHUNK, help=f"요청 하나의 기록 수 (최대 {MAX_CHUNK})")
    ap.add_argument("--dry-run", action="store_true", help="CSV 변환만 하고 API는 부르지 않는다")
    args = ap.parse_args(argv)

    if args.dry_run:
        p = prepare(args.run_dir)
        print(f"설비 {len(p.equipment)}대, 상태 기록 {len(p.states)}건, 고장·PM {len(p.maintenance)}건, "
              f"기간 {iso_z(p.window_from)} ~ {iso_z(p.window_to)}, 제외 {p.skipped}")
        return 0
    client = FactoryOpsClient(Credentials.from_env())
    t0 = time.time()
    try:
        summary = load_run(client, args.run_dir, args.run_id, args.chunk)
    except (ApiError, LoadConflict, ValueError) as e:
        print(f"적재 실패: {e}", file=sys.stderr)
        return 1
    print(f"완료 ({time.time() - t0:.0f}초): {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
