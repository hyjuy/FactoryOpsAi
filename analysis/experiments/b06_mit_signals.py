"""Li 등(arXiv 2612.06659)의 3단계(증착·바닥막 뚫기·본식각)별 센서 평균과 평균 스펙트럼을 원본에서 만든다. 원본은 읽기 전용."""
import argparse
from pathlib import Path

import h5py
import numpy as np
import pandas as pd

OUTPUT = Path(__file__).resolve().parents[1] / "output"
PHASES = ("deposition", "breakthrough", "main_etch")
# 논문은 F I 선 9개의 파장을 밝히지 않았다. 620~780 nm의 강한 F I 선에서 고른 것이며 논문과 다를 수 있다.
F_LINES = (623.96, 634.85, 641.37, 685.60, 690.25, 703.75, 712.79, 720.24, 739.87)
C2_LINE = 516.52
SENSORS = ["PlatenRFPeakToPeak", "PlatenRFLoadCapacitor", "SourceRFReflectedPower", "HeliumBPFlow", "Heater2Temp", "Heater4Temp", "ForeLinePressure"]


def phases(v):
    """표본마다 단계 번호 0·1·2, 플라스마가 꺼져 있으면 -1. 바닥막 뚫기는 SF6 중 하부 전력이 높은 구간(약 79 W, 본식각은 약 29 W)이다."""
    on = v.SourceRFLoadPower.to_numpy() > v.SourceRFLoadPower.max() / 2
    sf6 = v.Gas5Flow.to_numpy() > v.Gas5Flow.max() / 2
    return np.select([~on, ~sf6, v.PlatenRFLoadPower.to_numpy() > 55], [-1, 0, 1], 2)


def extract(raw, day, wafer, shift):
    stem, name = "Day_" + day.replace("-", "_"), f"Wafer_{wafer:02}"
    with h5py.File(raw / "Dictionary_process.nc", "r") as d, h5py.File(raw / "Process_data.nc", "r") as h:
        g = h[f"{stem}_{name}"]
        v = pd.DataFrame(d["data"][:][g["data"][:]], columns=[n.decode().split("_")[-1] for n in g["feature"][:]])
        t = g["times"][:] - g["times"][0]
    phase = phases(v)
    sensors = np.array([v.loc[phase == k, SENSORS].mean().to_numpy() for k in range(3)])
    with h5py.File(raw / "Dictionary_OES.nc", "r") as d, h5py.File(raw / f"{stem}.nc", "r") as h:
        table, g = d["data"][:], h[name]
        clock, wave = g["times"][:] - g["times"][0] + shift, g["wavelengths"][:]
        near = np.clip(np.searchsorted(t, clock), 1, len(t) - 1)
        near -= clock - t[near - 1] < t[near] - clock
        label = np.where((clock < t[0]) | (clock > t[-1]), -1, phase[near])
        dark, total = np.flatnonzero((wave >= 190) & (wave <= 240)), np.zeros((3, len(wave)))
        step = g["data"].chunks[0]
        for i in range(0, len(clock), step):
            block = table[g["data"][i:i + step]]
            block = block - np.median(block[:, dark], axis=1)[:, None]
            for k in range(3):
                total[k] += block[label[i:i + step] == k].sum(axis=0)
    return {"sensors": sensors, "spectrum": total / np.array([(label == k).sum() for k in range(3)])[:, None], "wave": wave,
            "seconds": np.array([(phase == k).sum() * .2 for k in range(3)])}


def features(z):
    """논문 부록 A의 12개 특징."""
    sensor = {n: z["sensors"][:, i] for i, n in enumerate(SENSORS)}
    wave, spectrum = z["wave"], z["spectrum"]

    def line(nm, k):
        window = np.flatnonzero((wave >= nm - 2.3) & (wave <= nm + .5))   # 저장된 파장축이 약 1.3 nm 짧다
        c = window[np.argmax(spectrum[k, window])]
        return spectrum[k, c - 1:c + 2].mean()
    f = [np.mean([line(x, k) for x in F_LINES]) for k in range(3)]
    return {"f_main": f[2], "c2_f_deposition": line(C2_LINE, 0) / f[0], "c2_share_deposition": line(C2_LINE, 0) / spectrum[0].sum(),
            "f703_f685_main": line(703.75, 2) / line(685.60, 2), "vpp_breakthrough": sensor["PlatenRFPeakToPeak"][1],
            "vpp_main": sensor["PlatenRFPeakToPeak"][2], "load_cap_main": sensor["PlatenRFLoadCapacitor"][2],
            "reflected_deposition": sensor["SourceRFReflectedPower"][0], "helium_main": sensor["HeliumBPFlow"][2],
            "heater2_main": sensor["Heater2Temp"][2], "heater4_main": sensor["Heater4Temp"][2], "foreline_main": sensor["ForeLinePressure"][2]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True, help="저장소 밖의 폴더")
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--table", type=Path, help="모든 웨이퍼가 끝난 뒤 특징표를 저장할 경로")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    wafers = pd.read_csv(OUTPUT / "b02" / "line_alignment_96.csv")
    for row in wafers.iloc[args.shard::args.shards].itertuples():
        target = args.cache / f"{row.day}_{row.wafer:02}.npz"
        if not target.exists():
            np.savez(target, **extract(args.raw, row.day, row.wafer, row.shift_s))
            print(target.stem, flush=True)
    if args.table:
        rows = []
        for row in wafers.itertuples():
            with np.load(args.cache / f"{row.day}_{row.wafer:02}.npz") as z:
                rows.append({"day": row.day, "wafer": row.wafer, **features(z), **dict(zip([p + "_s" for p in PHASES], z["seconds"]))})
        pd.DataFrame(rows).to_csv(args.table, index=False, float_format="%.8g")


if __name__ == "__main__":
    main()
