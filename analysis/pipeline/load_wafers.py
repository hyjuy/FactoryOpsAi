"""BOSCH 공개 실측의 웨이퍼 값(OES 요약, SF6 시간, 깊이, 점화 실패)과 채택 모델의 예측, 고친 깊이를 FactoryOps에 적재한다.

실행 (저장소 루트에서):
    python analysis/pipeline/load_wafers.py [--dry-run]

환경 변수는 load_run.py와 같다. 이미 저장된 값은 건너뛰고, 끝나면 저장된 값을 모두 다시 읽어 원본과 대조한다.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.client import Credentials, FactoryOpsClient  # noqa: E402

OUTPUT = Path(__file__).resolve().parents[1] / "output"
EQUIPMENT = {"code": "ETCH-BOSCH-01", "name": "BOSCH 공개 실측 식각 장비", "type": "Etch", "bay": "ETCH"}
RECIPE = "BOSCH-SF6-C4F8-100CYC"
MEASURED_RUN, MODEL_RUN, CORRECTED_RUN = "bosch-zenodo-17122442", "b06-ridge-leave-lot-out", "e2-gauge-repair"
CHUNK = 5000


def build() -> dict[tuple[str, str], dict[tuple[str, int, str], float]]:
    """(출처, runId) → {(로트, 웨이퍼, 항목): 값}. 로트 이름은 원본의 날짜다."""
    fdc = pd.read_csv(OUTPUT / "r3_fdc" / "wafer_fdc_features.csv").rename(columns={"si_etch_um": "MeasuredDepth"})
    oes = pd.read_csv(OUTPUT / "b02" / "line_oes_features_96.csv")
    oes = oes.rename(columns={c: "Oes" + "".join(part.capitalize() for part in c.split("_")) for c in oes.columns[2:]})
    model = pd.read_csv(OUTPUT / "b06" / "structure" / "adopted_with_range.csv")
    model = model[model.scope.str.startswith("로트 빼기")].rename(
        columns={"predicted_um": "PredictedDepth", "half_width_um": "PredictedDepthHalfWidth", "unusual": "UnusualProcess"})
    tries = pd.read_csv(OUTPUT / "e3" / "attempts.csv")
    strikes = (~tries.ok).groupby([tries.day, tries.wafer]).sum().rename("FailedStrikes").reset_index()
    fixed = pd.read_csv(OUTPUT / "e2" / "wafers.csv").rename(columns={"si_etch_fixed_um": "CorrectedDepth", "jump_points": "GaugeJumpPoints"})
    fixed[["day", "wafer"]] = fixed.experiment_key.str.split("_", expand=True)
    out = {}
    for key, frames in {("Measured", MEASURED_RUN): [fdc[["day", "wafer", "MeasuredDepth", "Sf6Seconds"]], oes, strikes],
                        ("Model", MODEL_RUN): [model[["day", "wafer", "PredictedDepth", "PredictedDepthHalfWidth", "UnusualProcess"]]],
                        ("Model", CORRECTED_RUN): [fixed[["day", "wafer", "CorrectedDepth", "GaugeJumpPoints"]]]}.items():
        values = {}
        for frame in frames:
            for row in frame.to_dict("records"):
                for name, value in row.items():
                    if name not in ("day", "wafer") and pd.notna(value):    # 깊이를 재지 못한 8장은 깊이만 빠진다
                        values[row["day"], int(row["wafer"]), name] = float(value)
        out[key] = values
    return out


def stored(client, equipment_id: int, run_id: str) -> dict[tuple[str, int, str], tuple[float, str, str]]:
    out, page = {}, 1
    while True:
        body = client.get(f"/api/equipment/{equipment_id}/wafer-results", runId=run_id, page=page, pageSize=CHUNK)
        out.update({(i["lotId"], i["waferNo"], i["parameter"]): (i["value"], i["source"], i["recipe"]) for i in body["items"]})
        if page * CHUNK >= body["totalCount"]:
            return out
        page += 1


def load(client, batches, log=print) -> int:
    """새로 저장한 건수를 돌려준다. 저장된 값이 원본과 하나라도 다르면 멈춘다."""
    found = {e["code"]: e for e in client.get("/api/equipment")}
    equipment = found.get(EQUIPMENT["code"]) or client.post("/api/equipment", EQUIPMENT)
    if equipment["type"] != EQUIPMENT["type"]:
        raise SystemExit(f"설비 {EQUIPMENT['code']}가 이미 {equipment['type']}로 등록되어 있다")
    added = 0
    for (source, run_id), values in batches.items():
        have = stored(client, equipment["id"], run_id)
        new = [{"equipmentCode": EQUIPMENT["code"], "lotId": lot, "waferNo": wafer, "recipe": RECIPE, "parameter": name, "value": value}
               for (lot, wafer, name), value in values.items() if (lot, wafer, name) not in have]
        for i in range(0, len(new), CHUNK):
            added += client.post("/api/imports/wafer-results", {"source": source, "runId": run_id, "records": new[i:i + CHUNK]})["imported"]
        have = stored(client, equipment["id"], run_id)
        # pandas 버전마다 CSV 소수의 마지막 자리를 다르게 읽을 수 있어 상대 오차 1e-12까지는 같은 값으로 본다.
        wrong = [k for k in values.keys() | have.keys() if k not in values or k not in have
                 or have[k][1:] != (source, RECIPE) or not math.isclose(have[k][0], values[k], rel_tol=1e-12)]
        log(f"{run_id} ({source}): 원본 {len(values)}건, 새로 저장 {len(new)}건, 저장된 {len(have)}건, 원본과 다른 값 {len(wrong)}건")
        if wrong:
            raise SystemExit(f"저장된 값이 원본과 다르다: {wrong[:3]}")
    return added


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="보내지 않고 건수만 본다")
    args = parser.parse_args()
    batches = build()
    if args.dry_run:
        for (source, run_id), values in batches.items():
            print(f"{run_id} ({source}): {len(values)}건, 웨이퍼 {len({k[:2] for k in values})}장")
        return
    load(FactoryOpsClient(Credentials.from_env()), batches)


if __name__ == "__main__":
    main()
