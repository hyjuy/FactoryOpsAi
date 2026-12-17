"""BOSCH 원본에서 전처리 비교에 필요한 신호만 읽어 웨이퍼별 npz로 저장한다. 원본은 읽기 전용으로 연다."""
import argparse
from pathlib import Path

import h5py
import numpy as np

LINES_NM = (685.60, 703.75, 516.52)  # F, F, C2. 창은 b02_oes_alignment.read와 같다
PROCESS = {"rf": "SourceRFLoadPower", "gas5": "Gas5Flow", "gas4": "Gas4Flow", "pressure": "Pressure"}


def extract(raw: Path, day: str, wafer: int, process_dict: np.ndarray, oes_dict: np.ndarray) -> dict:
    stem, name = "Day_" + day.replace("-", "_"), f"Wafer_{wafer:02}"
    out = {}
    with h5py.File(raw / "Process_data.nc", "r") as h:
        g = h[f"{stem}_{name}"]
        names = [n.decode().split("_")[-1] for n in g["feature"][:]]
        values, t = process_dict[g["data"][:]], g["times"][:]
        out["t"] = t - t[0]
        for key, column in PROCESS.items():
            out[key] = values[:, names.index(column)]
    with h5py.File(raw / f"{stem}.nc", "r") as h:
        g = h[name]
        s, wave, data = g["times"][:], g["wavelengths"][:], g["data"]
        out["s"], out["s_clock"] = s - s[0], s[0]
        dark = np.flatnonzero((wave >= 190) & (wave <= 240))
        windows = [np.flatnonzero((wave >= x - 2.3) & (wave <= x + .5)) for x in LINES_NM]
        blocks = [[] for _ in windows]
        invalid = 0
        for i in range(0, len(s), 512):
            codes = data[i:i + 512]
            invalid += int((codes >= len(oes_dict)).sum())
            base = np.median(oes_dict[codes[:, dark]], axis=1)[:, None]
            for block, window in zip(blocks, windows):
                block.append((oes_dict[codes[:, window]] - base).astype(np.float32))
        out["invalid_codes"] = invalid
        for k, (block, window) in enumerate(zip(blocks, windows)):
            out[f"line{k}"], out[f"wave{k}"] = np.concatenate(block), wave[window]
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True, help="저장소 밖의 폴더")
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    with h5py.File(args.raw / "Dictionary_process.nc", "r") as h:
        process_dict = h["data"][:]
    with h5py.File(args.raw / "Dictionary_OES.nc", "r") as h:
        oes_dict = h["data"][:]
    for path in sorted(args.raw.glob("Day_*.nc"))[args.shard::args.shards]:
        day = path.stem[4:].replace("_", "-")
        with h5py.File(path, "r") as h:
            wafers = [int(name[-2:]) for name in sorted(h)]
        for wafer in wafers:
            target = args.cache / f"{day}_{wafer:02}.npz"
            if not target.exists():
                np.savez(target, **extract(args.raw, day, wafer, process_dict, oes_dict))
        print(day, len(wafers), flush=True)


if __name__ == "__main__":
    main()
