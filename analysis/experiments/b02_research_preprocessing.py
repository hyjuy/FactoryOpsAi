"""BOSCH OES 공백 처리 → 시간 정렬(사후·가공 중) → 깊이 예측 비교.

평가는 로트를 하나씩 뺀다. 폴드마다 시험 로트 1개, 검증 로트 1개, 학습 로트 8개이고 공백 허용 길이·
검출 설정·증강 공백은 학습 로트에서만 정한다. 지시문: docs/prompts/bosch-oes-preprocessing-analysis.md
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import b02_oes_alignment as align  # noqa: E402
from experiments.b02_augmentation import LotSplit, WaferKey, augment_training_trace  # noqa: E402

TOL = align.TOL                      # 전환 일치 허용 ±0.6초
HOLD_GAP_S = 0.20                    # 채점 보류를 정하는 공백 길이 (모든 방식에 같은 값)
STEP = 0.05
MAX_GAPS = (0.1, 0.2, 0.5, np.inf)   # 이 길이까지만 보간하고 더 긴 공백은 비워 둔다. inf = 기존 방식
HOLDS = (0.0, 0.1, 0.2, 0.4)         # 가공 중 감시: 신호가 이만큼 유지돼야 알람
RF_ON, SF6_ON = 1400.0, 300.0        # 레시피 설정값의 절반. 가공 중에는 전체 최댓값을 알 수 없다
TRAIL_S = 0.2                        # 과거 값만 쓰는 이동 평균
LOCK_CYCLES = slice(2, 62)           # 가공 중 정렬을 확정하는 앞쪽 주기


def wafer_key(day, wafer):
    return WaferKey(date.fromisoformat(day), int(wafer))


def load_cache(folder: Path) -> dict:
    out = {}
    for path in sorted(folder.glob("*.npz")):
        with np.load(path) as z:
            w = {k: z[k] for k in z.files}
        w["peak"] = [int(np.argmax(np.percentile(w[f"line{k}"], 90, axis=0))) for k in range(3)]
        w["traces"] = traces(w, w["peak"])
        out[(path.stem[:10], int(path.stem[11:]))] = w
    return out


def traces(w, channels):
    return np.array([w[f"line{k}"][:, max(0, c - 1):c + 2].mean(axis=1) for k, c in enumerate(channels)])


def lot_splits(keys) -> list[LotSplit]:
    """폴드마다 시험 1·검증 1(바로 앞 로트)·학습 8 로트. LotSplit이 로트 중복을 거부한다."""
    days = sorted({d for d, _ in keys})
    pick = lambda chosen: frozenset(wafer_key(d, n) for d, n in keys if d in chosen)
    return [LotSplit(pick(set(days) - {day, days[i - 1]}), pick({days[i - 1]}), pick({day})) for i, day in enumerate(days)]


# ------------------------------------------------------------------ 공백

def gaps(s, limit):
    long = np.diff(s) > limit
    return s[:-1][long], s[1:][long]


def in_gap(x, s, limit, margin=0.0):
    left, right = gaps(s, limit)
    return ((x[:, None] + margin > left) & (x[:, None] - margin < right)).any(axis=1) if len(left) else np.zeros(len(x), bool)


def log_ratio(line):
    f = (np.maximum(line[0], 0) + np.maximum(line[1], 0)) / 2
    return np.log1p(f) - np.log1p(np.maximum(line[2], 0))


def peaks(s, line, optical, max_gap):
    """b02_oes_alignment.markers의 검출 규칙. max_gap보다 긴 공백은 보간하지 않고 비운다."""
    x = np.arange(0, s[-1], STEP)
    ratio = log_ratio(np.array([np.interp(x, s, v) for v in line]))
    seen = ~in_gap(x, s, max_gap)
    weight = gaussian_filter1d(seen.astype(float), .10 / STEP)
    smooth = np.divide(gaussian_filter1d(np.where(seen, ratio, 0), .10 / STEP), weight,
                       out=np.full(len(x), np.nan), where=weight > .5)
    grad = np.nan_to_num(np.gradient(smooth, STEP))
    found, _ = find_peaks(grad, distance=round(3.5 / STEP), prominence=1.5)
    found = x[found]
    return found[(found >= optical[0] - 2) & (found <= optical[1] + 2)]


def reference_window(gas_events, s, shift0):
    """평가할 후반 전환과 평가 가능 여부. 검출 결과를 쓰지 않고 시각 기록과 고정된 B02 시차로만 정한다."""
    core = gas_events[2:-2]
    ref = core[2 * len(core) // 3:]
    return ref, ~in_gap(ref - shift0, s, HOLD_GAP_S, TOL)


def score(ref, ok, candidates, s, shift0):
    candidates = candidates[(candidates >= ref[0] - TOL) & (candidates <= ref[-1] + TOL)]
    pairs = sorted((abs(c - r), i, j) for i, c in enumerate(candidates) for j, r in enumerate(ref) if abs(c - r) <= TOL)
    used, hit = {}, {}
    for _, i, j in pairs:
        if i not in used and j not in hit:
            used[i], hit[j] = j, i
    free = np.array([i not in used for i in range(len(candidates))], bool)
    extra = free & ~in_gap(candidates - shift0, s, HOLD_GAP_S, TOL) if len(candidates) else free
    matched = [j for j in hit if ok[j]]
    return {"refs": len(ref), "held": int((~ok).sum()), "matched": len(matched),
            "missed": int(ok.sum()) - len(matched), "extra": int(extra.sum()),
            "errors": [float(candidates[hit[j]] - ref[j]) for j in matched]}


def transplant(split, key, trace, donor, rng):
    """학습 웨이퍼 복사본에 다른 학습 웨이퍼의 공백 위치·길이와 무작위 시차를 옮긴다."""
    split.require_training((key, donor["key"]))
    delta = float(rng.uniform(-1, 1))
    s, values = trace[0], trace[1].T
    for left, right in zip(*gaps(donor["s"], 0.1)):
        scale = trace[0][-1] / donor["s"][-1]
        window = (left * scale + 1e-6, left * scale + (right - left))
        if window[0] <= s[0] or window[1] >= s[-1] or not ((s >= window[0]) & (s < window[1])).any():
            continue
        a = augment_training_trace(split, key, lambda _, s=s, v=values: (s, v), dropped_window_s=window)
        s, values = a.timestamps, a.values
    # 시차는 장비 쪽 기준이 아니라 OES 시각에 넣는다. 격자가 0초부터 시작하므로 음수 시각은 1초 여유로 막는다.
    a = augment_training_trace(split, key, lambda _: (s, values), time_shift_s=1 + delta)
    return a.timestamps, a.values.T, 1 + delta


# ------------------------------------------------------------------ 가공 중 감시 (미래 값을 쓰지 않음)

def trailing_mean(s, v, seconds):
    total = np.concatenate([[0], np.cumsum(v, dtype=float)])
    start = np.searchsorted(s, s - seconds, side="left")
    end = np.arange(1, len(s) + 1)
    return (total[end] - total[start]) / (end - start)


def optical_level(w, channels):
    """플라스마 켜짐을 판단할 광량 기준. 학습 웨이퍼에만 쓴다."""
    line = traces(w, channels)
    f = (line[0] + line[1]) / 2 + line[2]
    return (np.median(f[:100]) + np.median(f[len(f) // 4:3 * len(f) // 4])) / 2


def online(t, rf, gas, s, line, level, hold):
    """시작 시점과 앞쪽 60주기로 시차를 확정하고, 그 뒤에는 과거 샘플만으로 전환을 알린다."""
    on = rf > RF_ON
    events = t[1:][((gas > SF6_ON) & on)[1:] & ~((gas > SF6_ON) & on)[:-1]]
    if len(events) < LOCK_CYCLES.stop:
        return None
    early = events[LOCK_CYCLES]
    glow = trailing_mean(s, (line[0] + line[1]) / 2 + line[2], 0.5)
    lit = np.flatnonzero(glow > level)
    if not len(lit):
        return None
    anchor = t[np.flatnonzero(on)[0]] - s[lit[0]]
    ratio = trailing_mean(s, log_ratio(line), TRAIL_S)
    own = ratio[(s >= s[lit[0]]) & (s <= s[lit[0]] + 60)]   # 이 웨이퍼의 첫 1분 (정렬 확정 전)
    low, high = np.percentile(own, [10, 90])
    up, down = (low + high) / 2 + .15 * (high - low), (low + high) / 2 - .15 * (high - low)
    onset, alarm, armed, pending = [], [], False, None
    for time, value in zip(s[lit[0]:], ratio[lit[0]:]):
        if value < down:
            armed, pending = True, None
        elif armed and value > up:
            pending = time if pending is None else pending
            if time - pending >= hold:
                onset.append(pending), alarm.append(time)
                armed, pending = False, None
        elif value <= up:
            pending = None
    onset, alarm = np.array(onset), np.array(alarm)
    lock = early[-1] + 1.0
    known = onset[alarm + anchor <= lock + 2]
    if len(known) < 12:
        return None
    offsets = anchor + np.arange(-2, 2.01, STEP)
    errors = np.array([align.residual(early, known, o) for o in offsets])
    hits = (np.abs(errors) <= TOL).mean(axis=1)
    best = np.lexsort((np.minimum(np.abs(errors), 1.5).mean(axis=1), -hits))[0]
    if hits[best] < .9:
        return None
    return {"shift": float(offsets[best]), "lock": float(lock), "onset": onset, "alarm": alarm}


# ------------------------------------------------------------------ 실행

def fold_transitions(args):
    """한 폴드: 학습 로트에서 설정을 고르고 시험 로트를 한 번 채점한다."""
    cache_dir, baseline_path, index, seed = args
    cache = load_cache(Path(cache_dir))
    base = pd.read_csv(baseline_path).set_index(["day", "wafer"])
    split = lot_splits(cache)[index]
    name = lambda k: (k.day.isoformat(), k.wafer)
    train, test = sorted(map(name, split.train)), sorted(map(name, split.test))
    rng = np.random.default_rng([seed, index])
    shared = {}
    for key in train + test + sorted(map(name, split.validation)):
        w = cache[key]
        gas_events, rf_edges, optical, full, _, _ = align.markers(w["t"], w["rf"], w["gas5"], w["s"], w["traces"])
        shift0 = float(base.loc[key, "shift_s"])
        shared[key] = {"gas": gas_events, "rf": rf_edges, "optical": optical, "full": full, "shift0": shift0,
                       "ref": reference_window(gas_events, w["s"], shift0)}

    def offline(key, s, line, shift0, optical, max_gap):
        g = shared[key]
        found = peaks(s, line, optical, max_gap)
        record, shift = align.run_gate(g["gas"], found, g["rf"] - optical)
        ref, ok = reference_window(g["gas"], s, shift0)
        candidates = found + shift if shift is not None else np.array([])
        return score(ref, ok, candidates, s, shift0), shift

    # 1) 공백 허용 길이: 증강 학습 복사본으로 고른 값과 학습 원본으로 고른 값을 따로 둔다
    donors = [dict(key=wafer_key(*k), s=cache[k]["s"]) for k in train if len(gaps(cache[k]["s"], 0.1)[0])]
    cost = {"augmented": dict.fromkeys(MAX_GAPS, 0), "original": dict.fromkeys(MAX_GAPS, 0)}
    simulated, train_rows = [], []
    for key in train:
        w = cache[key]
        s2, line2, delta = transplant(split, wafer_key(*key), (w["s"], w["traces"]), donors[rng.integers(len(donors))], rng)
        optical2 = align.markers(w["t"], w["rf"], w["gas5"], s2, line2)[2]
        for max_gap in MAX_GAPS:
            r, original_shift = offline(key, w["s"], w["traces"], shared[key]["shift0"], shared[key]["optical"], max_gap)
            a, moved_shift = offline(key, s2, line2, shared[key]["shift0"] - delta, optical2, max_gap)
            cost["original"][max_gap] += r["missed"] + r["extra"]
            cost["augmented"][max_gap] += a["missed"] + a["extra"]
            train_rows.append({"fold": test[0][0], "max_gap_s": max_gap, **{k: a[k] for k in ("refs", "held", "matched", "missed", "extra")}})
            if max_gap == np.inf:
                simulated.append(np.nan if moved_shift is None or original_shift is None else moved_shift - (original_shift - delta))
    chosen = {k: min(v, key=lambda g: (v[g], -g)) for k, v in cost.items()}   # 동점이면 기존 방식에 가까운 쪽

    # 2) 가공 중 감시: 채널·광량 기준·유지 시간을 학습 로트에서 고른다
    channels = [int(np.bincount([cache[k]["peak"][i] for k in train]).argmax()) for i in range(3)]
    level = float(np.median([optical_level(cache[k], channels) for k in train]))

    def live(key, hold):
        w, g = cache[key], shared[key]
        out = online(w["t"], w["rf"], w["gas5"], w["s"], traces(w, channels), level, hold)
        ref, ok = g["ref"]
        if out is None:
            return score(ref, ok, np.array([]), w["s"], g["shift0"]), None
        after = out["alarm"] + out["shift"] > out["lock"]
        return score(ref, ok, (out["onset"] + out["shift"])[after], w["s"], g["shift0"]), out

    live_cost = {h: sum(r["missed"] + r["extra"] for r in (live(k, h)[0] for k in train)) for h in HOLDS}
    hold = min(live_cost, key=lambda h: (live_cost[h], h))

    # 3) 시험 로트 (원본)
    rows = []
    for key in test:
        w, g = cache[key], shared[key]
        assert np.array_equal(peaks(w["s"], w["traces"], g["optical"], np.inf), g["full"])
        settings = {f"offline_max_gap_{m}": m for m in MAX_GAPS} | {f"offline_selected_{k}": m for k, m in chosen.items()}
        for label, max_gap in settings.items():
            r, shift = offline(key, w["s"], w["traces"], g["shift0"], g["optical"], max_gap)
            rows.append({"day": key[0], "wafer": key[1], "method": label, "setting": max_gap, "shift_s": shift,
                         "aligned": shift is not None, **r})
        for label, h in {**{f"online_hold_{h}": h for h in HOLDS}, "online_selected": hold}.items():
            r, out = live(key, h)
            rows.append({"day": key[0], "wafer": key[1], "method": label, "setting": h, "shift_s": out and out["shift"],
                         "aligned": out is not None, "lock_s": out and out["lock"],
                         "alarm_wait_s": float(np.median(out["alarm"] - out["onset"])) if out else np.nan, **r})
    choice = {"fold": test[0][0], "validation_lot": name(next(iter(split.validation)))[0], "train_lots": sorted({d for d, _ in train}),
              "max_gap_from_augmented": chosen["augmented"], "max_gap_from_original": chosen["original"],
              "online_hold_s": hold, "channels": channels, "optical_level": level,
              "cost_augmented": {str(k): v for k, v in cost["augmented"].items()},
              "cost_original": {str(k): v for k, v in cost["original"].items()}}
    return rows, choice, simulated, train_rows


def gap_diagnosis(cache):
    wafers, events = [], []
    for (day, wafer), w in cache.items():
        s, t, dt = w["s"], w["t"], np.diff(w["s"])
        gas_events, rf_edges, optical, *_ = align.markers(t, w["rf"], w["gas5"], s, w["traces"])
        shift = w["shift0"]
        row = {"day": day, "wafer": wafer, "samples": len(s), "non_increasing": int((dt <= 0).sum()),
               "invalid_codes": int(w["invalid_codes"]), "dt_median_s": np.median(dt), "dt_p99_s": np.percentile(dt, 99),
               "max_gap_s": dt.max(), "oes_start_on_process_clock_s": shift, "oes_end_on_process_clock_s": s[-1] + shift,
               "process_end_s": t[-1], "process_only_before_s": max(0, shift), "process_only_after_s": max(0, t[-1] - s[-1] - shift)}
        for limit in (.1, .2, .5, 1.):
            row[f"gaps_over_{limit}s"] = int((dt > limit).sum())
        wafers.append(row)
        for left, right in zip(*gaps(s, HOLD_GAP_S)):
            a, b = left + shift, right + shift
            inside = (t > a) & (t < b)
            if not inside.any():
                inside = np.zeros(len(t), bool)
                inside[np.argmin(abs(t - (a + b) / 2))] = True
            events.append({"day": day, "wafer": wafer, "start_s": a, "end_s": b, "length_s": right - left,
                           "process_samples": int(((t > a) & (t < b)).sum()), "plasma_on": bool((w["rf"][inside] > RF_ON).all()),
                           "rf_w": w["rf"][inside].mean(), "gas5": w["gas5"][inside].mean(), "gas4": w["gas4"][inside].mean(),
                           "pressure": w["pressure"][inside].mean(),
                           "sf6_start_inside": bool(((gas_events > a) & (gas_events < b)).any())})
    return pd.DataFrame(wafers), pd.DataFrame(events)


def restoration(cache, days, rng, repeats=4):
    """학습 로트의 정상 구간을 가리고 로그비 복원 오차를 잰다. 가린 실제 값을 정답으로 쓴다."""
    rows = []
    for (day, wafer), w in cache.items():
        if day not in days:
            continue
        s, ratio = w["s"], log_ratio(w["traces"])
        gas_events = align.markers(w["t"], w["rf"], w["gas5"], s, w["traces"])[0] - w["shift0"]
        for length in (.1, .2, .4, .8, 1.6):
            for crossing in (True, False):
                for _ in range(repeats):
                    event = rng.choice(gas_events[2:-2])
                    middle = event if crossing else event + 2.2   # SF6 단계 중간
                    hide = (s > middle - length / 2) & (s < middle + length / 2)
                    near = (s > middle - length) & (s < middle + length)
                    if hide.sum() < 1 or np.diff(s[near]).max(initial=0) > .1:
                        continue
                    for method, guess in (("linear", np.interp(s[hide], s[~hide], ratio[~hide])),
                                          ("hold_last", np.full(hide.sum(), ratio[np.flatnonzero(hide)[0] - 1]))):
                        rows.append({"length_s": length, "crosses_transition": crossing, "method": method,
                                     "mae": np.abs(guess - ratio[hide]).mean()})
    return pd.DataFrame(rows).groupby(["length_s", "crosses_transition", "method"]).mae.agg(["size", "mean", "median"]).reset_index()


def clock_drift(cache):
    """앞쪽 주기로 정한 고정 시차의 잔차가 시간에 따라 커지는지 본다."""
    rows = []
    for (day, wafer), w in cache.items():
        gas_events, rf_edges, optical, found, *_ = align.markers(w["t"], w["rf"], w["gas5"], w["s"], w["traces"])
        error = align.residual(gas_events[2:-2], found, w["shift0"])
        good = np.abs(error) <= TOL
        slope = np.polyfit(gas_events[2:-2][good], error[good], 1)[0]
        rows.append({"day": day, "wafer": wafer, "drift_s_per_600s": slope * 600})
    return pd.DataFrame(rows)


METRICS = ["refs", "held", "matched", "missed", "extra"]


def transition_summary(rows):
    out = []
    for method, g in rows.groupby("method", sort=False):
        n = g[METRICS].sum()
        e = np.abs(np.concatenate([np.array(x) for x in g["errors"]]))
        out.append({"method": method, "wafers": len(g), "aligned_wafers": int(g.aligned.sum()), **n.to_dict(),
                    "recall": n.matched / (n.matched + n.missed), "precision": n.matched / (n.matched + n.extra),
                    "coverage": (n.refs - n.held) / n.refs, "matched_per_ref": n.matched / n.refs,
                    "abs_error_median_s": np.median(e), "abs_error_p95_s": np.percentile(e, 95)})
    return pd.DataFrame(out)


def split_table(cache, depth_wafers):
    rows = []
    for fold in lot_splits(cache):
        test_day = next(iter(fold.test)).day.isoformat()
        for role in ("train", "validation", "test"):
            for k in sorted(getattr(fold, role)):
                day = k.day.isoformat()
                rows.append({"fold": test_day, "role": role, "lot": sorted({d for d, _ in cache}).index(day) + 1, "day": day,
                             "wafer": k.wafer, "source_file": f"Day_{day.replace('-', '_')}.nc", "source_group": f"Wafer_{k.wafer:02}",
                             "has_depth": (day, k.wafer) in depth_wafers})
    return pd.DataFrame(rows)


def main():
    from concurrent.futures import ProcessPoolExecutor

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True, help="b02_research_signals.py의 출력")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    output = Path(__file__).resolve().parents[1] / "output"
    baseline = output / "b02" / "line_alignment_96.csv"
    cache = load_cache(args.cache)
    frozen = pd.read_csv(baseline).set_index(["day", "wafer"]).shift_s
    if set(cache) != set(frozen.index):
        raise ValueError("캐시와 B02 정렬표의 웨이퍼가 다르다")
    for key, w in cache.items():
        w["shift0"] = float(frozen[key])
    depth = pd.read_csv(output / "r3_fdc" / "wafer_fdc_features.csv").dropna(subset=["si_etch_um"])
    save = lambda frame, name: frame.to_csv(args.out / name, index=False, float_format="%.6g")
    save(split_table(cache, set(zip(depth.day, depth.wafer))), "splits.csv")
    wafers, events = gap_diagnosis(cache)
    save(wafers, "gap_by_wafer.csv"), save(events, "gap_events.csv")
    days = sorted({d for d, _ in cache})
    save(restoration(cache, days[:4], np.random.default_rng(args.seed)), "gap_restoration.csv")
    save(clock_drift(cache), "clock_drift.csv")
    jobs = [(str(args.cache), str(baseline), i, args.seed) for i in range(len(days))]
    with ProcessPoolExecutor(args.workers) as pool:
        results = list(pool.map(fold_transitions, jobs))
    rows = pd.DataFrame([r for result in results for r in result[0]])
    summary = transition_summary(rows)
    save(rows.drop(columns="errors"), "transitions_by_wafer.csv"), save(summary, "transitions_summary.csv")
    save(pd.DataFrame([r for x in results for r in x[3]]).groupby("max_gap_s")[METRICS].sum().reset_index(), "augmented_training_transitions.csv")
    error = np.abs(np.array([e for x in results for e in x[2]], float))
    info = {"seed": args.seed, "folds": [x[1] for x in results],
            "simulated_shift": {"copies": len(error), "held": int(np.isnan(error).sum()), "median_abs_error_s": float(np.nanmedian(error)),
                                "p95_abs_error_s": float(np.nanpercentile(error, 95))}}
    (args.out / "transition_settings.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(summary.round(3).to_string(index=False))
    print(json.dumps(info["simulated_shift"]), [(f["fold"], f["max_gap_from_augmented"], f["max_gap_from_original"], f["online_hold_s"]) for f in info["folds"]])


if __name__ == "__main__":
    main()
