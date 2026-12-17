"""B01: audit daily BOSCH OES files without modifying the input directory."""
import argparse
import csv
from collections import Counter
from datetime import date
from pathlib import Path
import re

import h5py
import numpy as np


def check_group(group, dictionary):
    t, w, data = group["times"][:], group["wavelengths"][:], group["data"]
    info = dict(samples=t.size, wavelengths=w.size, shape=str(data.shape))
    errors = []
    for name, axis in (("time", t), ("wavelength", w)):
        if (axis.ndim != 1 or axis.size < 2 or not np.isfinite(axis).all()
                or not (axis[1:] > axis[:-1]).all()):
            errors.append(name)
    if data.shape != (t.size, w.size):
        errors.append("shape")
    elif data.dtype.kind not in "iu":
        errors.append("encoding")
    else:
        # Check the entire signal in bounded blocks, including explicit fill codes.
        invalid = 0
        for start in range(0, len(data), 512):
            block = data[start:start + 512]
            bad = (block < 0) | (block >= len(dictionary))
            for attr in ("_FillValue", "missing_value"):
                if attr in data.attrs:
                    bad |= np.isin(block, data.attrs[attr])
            if not np.isfinite(dictionary).all():
                bad |= ~np.isfinite(dictionary[block.clip(0, len(dictionary) - 1)])
            invalid += int(bad.sum())
        info["invalid_codes"] = invalid
        if invalid:
            errors.append("signal")
    return dict(info, status="+".join(errors) or "ok")


def audit(raw, features):
    with features.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    keys = [(date.fromisoformat(r["day"]).isoformat(), int(r["wafer"])) for r in rows]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("Empty or duplicate FDC keys")
    with h5py.File(raw / "Dictionary_OES.nc", "r") as f:
        dictionary = f["data"][:]
    if dictionary.ndim != 1 or not dictionary.size:
        raise ValueError("Invalid OES dictionary")

    days = {day for day, _ in keys}
    for path in raw.glob("Day_*.nc*"):
        if re.fullmatch(r"Day_\d{4}_\d\d_\d\d\.nc(?:\.part)?", path.name):
            days.add(date.fromisoformat(path.name[4:14].replace("_", "-")).isoformat())
    files, observed = {}, {}
    for day in sorted(days):
        path = raw / ("Day_" + day.replace("-", "_") + ".nc")
        part = path.with_suffix(".nc.part").is_file()
        record = files[day] = dict(day=day, partial=part, file_status="partial" if part else "missing")
        if not path.is_file():
            continue
        try:
            with h5py.File(path, "r") as f:
                record["file_status"] = "readable" if len(f) else "empty"
                for name in f:
                    if not re.fullmatch(r"Wafer_\d+", name):
                        record["file_status"] = "unexpected_group"
                        continue
                    key = day, int(name[6:])
                    if key in observed:
                        observed[key] = dict(status="duplicate")
                        continue
                    try:
                        observed[key] = check_group(f[name], dictionary)
                    except (KeyError, OSError, TypeError, ValueError) as exc:
                        observed[key] = dict(status="invalid_group", detail=str(exc))
        except (OSError, RuntimeError) as exc:
            record.update(file_status="corrupt", detail=str(exc))

    fdc = dict(zip(keys, rows))
    joined = []
    for day, wafer in sorted(set(fdc) | set(observed)):
        key = day, wafer
        source = fdc.get(key, {})
        depth = source.get("si_etch_um", "")
        status = files[day]["file_status"]
        result = observed.get(key, dict(status="missing_group" if status == "readable" else status))
        joined.append(dict(day=day, wafer=wafer, lot=source.get("lot", ""), fdc=key in fdc,
                           si_etch_um=depth, depth_valid=bool(depth and np.isfinite(float(depth))),
                           **result))
    for day, record in files.items():
        daily = [r for r in joined if r["day"] == day]
        valid = [r for r in daily if r["fdc"] and r["status"] == "ok"]
        record.update(expected=sum(r["fdc"] for r in daily), matched=len(valid),
                      depth=sum(r["depth_valid"] for r in valid),
                      extra=sum(not r["fdc"] for r in daily))
    return list(files.values()), joined


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", required=True, type=Path)
    parser.add_argument("--features", type=Path, default=Path(__file__).resolve().parents[1]
                        / "output/r3_fdc/wafer_fdc_features.csv")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(args.raw.resolve()):
        parser.error("Output must be outside raw")
    files, joined = audit(args.raw, args.features)
    args.out.mkdir(parents=True, exist_ok=False)
    for name, rows in (("days", files), ("wafers", joined)):
        with (args.out / (name + ".csv")).open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            writer.writeheader()
            writer.writerows(rows)
    print(Counter(r["status"] for r in joined))
    print("matched", sum(r["matched"] for r in files), "depth", sum(r["depth"] for r in files))


if __name__ == "__main__":
    main()
