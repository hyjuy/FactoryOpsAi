"""R3-3 1부: 실측 식각 설비 데이터로 FDC/SPC — 센서 요약값 관리도, 알람 설계, drift 모양, 계측 검증, 가상 계측.

데이터: Sayyed et al. (2025), "A Multi-Model Dataset for BOSCH Plasma-Etching: Optical Emission Spectra,
Process Parameters, and Wafer Measurements for Data-Driven Plasma Modeling", Zenodo,
https://doi.org/10.5281/zenodo.17122442 (CC BY 4.0). SPTS Omega i2L DSi Rapier, SF6/C4F8 BOSCH 공정
(점화 1초 + 100사이클 × (SF6 4.5초 + C4F8 1.5초)), 2024-07-02 ~ 08-22 10로트 96장, 공정 변수 31~44개 5Hz.
원본은 저장소에 넣지 않는다 (analysis/output/raw/ 는 .gitignore). 아래 파일을 RAW 에 둔다:
  Process_data.nc, Dictionary_process.nc, Si_Oxide_etch_89_points.csv, Si_Oxide_etch_9_points.csv

계산 순서:
1. 웨이퍼마다 5Hz 시계열을 디코딩(16비트 값 → 사전 표)하고, SF6 단계(플라스마 켜짐 + SF6 유량) 평균을
   FDC 요약값으로 만든다. "처리 1회 = 항목별 요약값 1개"라는 이슈 #22 규약과 같은 모양이다.
2. 계측: 89점(2025년 2월 측정)과 9점(실험 당일 측정)의 웨이퍼별 평균 Si 식각 깊이, 산화막(마스크) 식각, 선택비.
   두 계측을 같은 위치끼리 비교해 계측 시스템이 일관된지 먼저 확인한다(gauge_comparison).
3. SPC: 첫 2로트(20장)를 Phase I으로 한계를 정하고 나머지 76장을 처리 순서대로 판정한다.
   규칙은 R3-4 API(WesternElectricRules.cs)와 같은 WE1~WE4, 그리고 EWMA(λ=0.2, L=3).
   σ를 두 방식으로 잡아 알람 수를 비교한다: 이동범위(MR, 짧은 변동만) / 전체 표준편차(로트 사이 변동 포함).
4. 추세: 로트 평균을 날짜에 회귀해 관리 한계에 닿는 날을 예측한다 (상태 기준 PM의 근거).
5. 로트 안 drift: 로트마다 웨이퍼 순번에 대한 기울기. 세정 없이 연속 처리할 때 값이 어떻게 변하는가.
6. 가상 계측(VM): 로트 하나씩 빼고 학습하는 교차검증으로 센서 요약값 → Si 식각 깊이·선택비 예측.
7. R3-4 API에 넣을 수 있는 sensor_log.csv (이슈 #22 형식, Etch의 ChamberPressure·RfPower).

실행 (저장소 루트에서): python analysis/experiments/r3_fdc_bosch.py   (약 5초)
결과: analysis/output/r3_fdc/
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ANALYSIS = Path(__file__).resolve().parents[1]
RAW = ANALYSIS / "output" / "raw" / "bosch-etch"
OUT = ANALYSIS / "output" / "r3_fdc"

PREFIX = "Stat3_Etch_MV_"

# FDC 요약값으로 쓰는 공정 변수 (SF6 단계 평균). 처리 내내 상수인 변수(Heater1, EPD 등)는 뺐다.
# 이름은 원본 그대로다. Gas5 = SF6(600 sccm), Gas4 = C4F8 로 본다(BOSCH 단계 전환에 맞춰 켜지고 꺼진다).
FEATURES = [
    "Pressure",
    "ForeLinePressure",
    "SourceRFLoadPower",
    "SourceRFReflectedPower",
    "PlatenRFLoadPower",
    "PlatenDcBias",
    "PlatenRFLoadCapacitor",
    "PlatenRFTuningCapacitor",
    "HeliumBPFlow",
    "Heater2Temp",
    "Heater3Temp",
    "Heater4Temp",
    "Gas2Flow",
    "Gas7Flow",
]

# Lot_status.xlsx: 로트 앞의 컨디셔닝(O2 → O2/SF6 세정) 반복 횟수와 장소. C = 척, Si/SiO2 = 더미 웨이퍼
LOT_CONDITIONING = {1: "3C", 2: "1C", 3: "9C", 4: "3C-Si", 5: "1C-Si", 6: "9C-Si",
                    7: "3C-SiO2", 8: "3C-SiO2", 9: "3C", 10: "3C-SiO2"}

PHASE1_LOTS = 2          # 첫 2로트(2024-07-02, 07-05)로 관리 한계를 정한다
EWMA_LAMBDA = 0.2
EWMA_L = 3.0
D2 = 1.128               # 이동범위(n=2)의 d2 상수
RIDGE_ALPHA = 1.0
TREND_PARAM = "PlatenDcBias"

# sensor_log.csv: 원본 시각은 웨이퍼마다 0초부터 다시 시작해 실제 시각이 없다.
# 그래서 실험 날짜 09:00에 시작해 웨이퍼마다 12분(공정 약 11.5분 + 휴지 1분, Readme)씩 더한 시각을 쓴다.
EXPORT_TOOL = "ETCH-BOSCH-01"
EXPORT_PARAMS = {  # 이슈 #22 규약 이름 → (원본 변수, 단위 배율)
    "ChamberPressure": ("Pressure", 1000.0),      # 원본 0.042 → 42 mTorr 로 본다 (단위 가정, 문서 2장)
    "RfPower": ("SourceRFLoadPower", 1.0),         # W
}

MET_COLS = ["si_etch_um", "si_uniformity_pct", "oxide_etch_um", "selectivity"]
MET9_COLS = ["si_etch_9_um", "oxide_etch_9_um", "selectivity_9"]


# ---------------------------------------------------------------- 1. 디코딩과 FDC 요약값

def decode(encoded: np.ndarray, dictionary: np.ndarray) -> np.ndarray:
    """16비트 부호 값 → 실제 값. 원본은 무손실 사전 압축이다(Readme 2.2)."""
    return dictionary[encoded.astype(np.int64)]


def phase_masks(df: pd.DataFrame) -> dict[str, np.ndarray]:
    """플라스마가 켜진 구간과 그 안의 SF6(식각)·C4F8(보호막) 단계."""
    on = df["SourceRFLoadPower"].to_numpy() > 0.5 * df["SourceRFLoadPower"].max()
    sf6 = on & (df["Gas5Flow"].to_numpy() > 0.5 * df["Gas5Flow"].max())
    c4f8 = on & (df["Gas4Flow"].to_numpy() > 0.5 * df["Gas4Flow"].max())
    return {"on": on, "sf6": sf6, "c4f8": c4f8}


def wafer_features(df: pd.DataFrame, hz: float = 5.0) -> dict[str, float]:
    """웨이퍼 하나의 FDC 요약값: SF6 단계 평균, 단계 시간(초)."""
    m = phase_masks(df)
    out = {f: float(df.loc[m["sf6"], f].mean()) for f in FEATURES if f in df}
    out["PlasmaOnSeconds"] = m["on"].sum() / hz
    out["Sf6Seconds"] = m["sf6"].sum() / hz
    out["C4f8Seconds"] = m["c4f8"].sum() / hz
    return out


def load_process(raw: Path = RAW) -> pd.DataFrame:
    """Process_data.nc → 웨이퍼 96장 × FDC 요약값. 로트 번호와 처리 순서(seq)를 붙인다."""
    import h5py  # NetCDF4 = HDF5. 원본이 있을 때만 필요하다.

    with h5py.File(raw / "Dictionary_process.nc", "r") as h:
        dictionary = h["data"][:]
    rows = []
    with h5py.File(raw / "Process_data.nc", "r") as h:
        for group in sorted(h.keys()):            # Day_2024_07_02_Wafer_01 …
            g = h[group]
            names = [n.decode() if isinstance(n, bytes) else str(n) for n in g["feature"][:]]
            df = pd.DataFrame(decode(g["data"][:], dictionary), columns=[n.removeprefix(PREFIX) for n in names])
            rows.append({"day": group[4:14].replace("_", "-"), "wafer": int(group[-2:]), **wafer_features(df)})
    out = pd.DataFrame(rows).sort_values(["day", "wafer"]).reset_index(drop=True)
    out["lot"] = out["day"].rank(method="dense").astype(int)
    out["conditioning"] = out["lot"].map(LOT_CONDITIONING)
    out["seq"] = np.arange(1, len(out) + 1)
    return out


def _wafer_key(m: pd.DataFrame) -> pd.DataFrame:
    m = m.copy()
    m["day"] = m["experiment_key"].str[:10]
    m["wafer"] = m["experiment_key"].str[11:].astype(int)
    return m


def load_metrology(raw: Path = RAW) -> pd.DataFrame:
    """89점 계측(2025년 2월) → 웨이퍼별 평균 식각 깊이(µm), 균일도(%), 선택비."""
    m = _wafer_key(pd.read_csv(raw / "Si_Oxide_etch_89_points.csv"))
    g = m.groupby(["day", "wafer"])
    out = pd.DataFrame({
        "si_etch_um": g["si_etch"].mean(),
        "si_uniformity_pct": g["si_etch"].std() / g["si_etch"].mean() * 100,
        "oxide_etch_um": g["oxide_etch"].mean(),
        "postox_nan_points": g["postox_thickness_nan"].apply(lambda s: int(s.isna().sum())),
    }).reset_index()
    out["selectivity"] = out["si_etch_um"] / out["oxide_etch_um"]
    return out


def load_metrology9(raw: Path = RAW) -> pd.DataFrame:
    """9점 계측(실험 당일, 반사계 + 단차계) → 웨이퍼별 평균."""
    m = _wafer_key(pd.read_csv(raw / "Si_Oxide_etch_9_points.csv").dropna(subset=["experiment_key"]))
    g = m.groupby(["day", "wafer"])
    out = pd.DataFrame({"si_etch_9_um": g["si_etch"].mean(), "oxide_etch_9_um": g["oxide_etch"].mean()}).reset_index()
    out["selectivity_9"] = out["si_etch_9_um"] / out["oxide_etch_9_um"]
    return out


def gauge_comparison(raw: Path = RAW) -> pd.DataFrame:
    """같은 웨이퍼·같은 위치의 9점과 89점 값을 로트별로 비교한다.
    d_*: 89점 − 9점 (µm). sd_d_postox: 점마다 차이의 표준편차 (두 장비의 점 단위 일치도)."""
    a = pd.read_csv(raw / "Si_Oxide_etch_89_points.csv")
    b = pd.read_csv(raw / "Si_Oxide_etch_9_points.csv").dropna(subset=["experiment_key"])
    m = _wafer_key(b.merge(a, on=["experiment_key", "X", "Y"], suffixes=("_9", "_89")))
    m["d_postox"] = m["postox_thickness_89"] - m["postox_thickness_9"]
    m["d_step"] = m["stepheight_89"] - m["stepheight_9"]
    m["d_oxide_etch"] = m["oxide_etch_89"] - m["oxide_etch_9"]
    g = m.groupby("day")
    return pd.DataFrame({
        "points": g.size(),
        "postox_9_um": g["postox_thickness_9"].mean(),
        "postox_89_um": g["postox_thickness_89"].mean(),
        "d_postox_um": g["d_postox"].mean(),
        "sd_d_postox_um": g["d_postox"].std(),
        "d_stepheight_um": g["d_step"].mean(),
        "oxide_etch_9_um": g["oxide_etch_9"].mean(),
        "oxide_etch_89_um": g["oxide_etch_89"].mean(),
        "d_oxide_etch_um": g["d_oxide_etch"].mean(),
    }).reset_index()


# ---------------------------------------------------------------- 2. SPC: 관리 한계, WE 규칙, EWMA

@dataclass(frozen=True)
class Limit:
    center: float
    sigma: float


def phase1_limit(phase1: np.ndarray, method: str = "mr") -> Limit:
    """center = 평균. σ: "mr" = 이동범위 평균 ÷ d2 (개별값 관리도 교과서 방식, 짧은 변동만),
    "total" = 표본 표준편차 (로트 사이 변동까지 포함)."""
    x = np.asarray(phase1, dtype=float)
    if method == "mr":
        mr = np.abs(np.diff(x))
        sigma = float(mr.mean() / D2) if len(mr) else 0.0
    elif method == "total":
        sigma = float(x.std(ddof=1)) if len(x) > 1 else 0.0
    else:
        raise ValueError(method)
    return Limit(float(x.mean()), sigma)


def we_violations(z: np.ndarray, i: int) -> list[str]:
    """i번째 점이 완성하는 Western Electric 위반. R3-4의 WesternElectricRules.cs와 같은 정의:
    WE1 1점이 3σ 밖 / WE2 최근 3점 중 2점이 같은 쪽 2σ 밖 / WE3 최근 5점 중 4점이 같은 쪽 1σ 밖 /
    WE4 연속 8점이 같은 쪽. WE2·WE3은 i번째 점 자체가 그 구역 밖이어야 위반이다."""
    out = []
    zi = z[i]
    if abs(zi) > 3:
        out.append("WE1")
    for rule, window, needed, limit in (("WE2", 3, 2, 2.0), ("WE3", 5, 4, 1.0)):
        if abs(zi) > limit:
            side = np.sign(zi)
            lo = max(0, i - window + 1)
            if int(np.sum(z[lo:i + 1] * side > limit)) >= needed:
                out.append(rule)
    if i >= 7:
        side = np.sign(zi)
        if side != 0 and np.all(np.sign(z[i - 7:i + 1]) == side):
            out.append("WE4")
    return out


def ewma(x: np.ndarray, center: float, lam: float = EWMA_LAMBDA) -> np.ndarray:
    out = np.empty(len(x))
    prev = center
    for i, v in enumerate(x):
        prev = lam * v + (1 - lam) * prev
        out[i] = prev
    return out


def ewma_sigma(sigma: float, n: int, lam: float = EWMA_LAMBDA) -> np.ndarray:
    """EWMA 통계량의 표준편차 (시작 직후의 좁은 한계 포함)."""
    i = np.arange(1, n + 1)
    return sigma * np.sqrt(lam / (2 - lam) * (1 - (1 - lam) ** (2 * i)))


def spc_monitor(data: pd.DataFrame, columns: list[str], phase1_mask: np.ndarray,
                method: str = "mr") -> tuple[pd.DataFrame, pd.DataFrame]:
    """변수마다 Phase I 한계로 Phase II를 판정한다. 반환: (한계 표, 위반 표)."""
    limits, events = [], []
    for col in columns:
        x = data[col].to_numpy(dtype=float)
        lim = phase1_limit(x[phase1_mask], method)
        limits.append({"parameter": col, "method": method, "center": lim.center, "sigma": lim.sigma,
                       "lcl": lim.center - 3 * lim.sigma, "ucl": lim.center + 3 * lim.sigma})
        if lim.sigma <= 0:
            continue
        z = (x - lim.center) / lim.sigma
        e = ewma(x, lim.center)
        es = ewma_sigma(lim.sigma, len(x))
        for i in np.flatnonzero(~phase1_mask):
            rules = we_violations(z, i)
            if abs(e[i] - lim.center) > EWMA_L * es[i]:
                rules.append("EWMA")
            for r in rules:
                events.append({"parameter": col, "method": method, "seq": int(data["seq"].iloc[i]),
                               "day": data["day"].iloc[i], "wafer": int(data["wafer"].iloc[i]),
                               "rule": r, "value": x[i], "z": z[i]})
    cols = ["parameter", "method", "seq", "day", "wafer", "rule", "value", "z"]
    return pd.DataFrame(limits), pd.DataFrame(events, columns=cols)


def first_alarms(events: pd.DataFrame, n_phase2: int) -> pd.DataFrame:
    """변수·규칙마다 처음 울린 웨이퍼와, Phase II 웨이퍼 중 그 규칙이 울린 비율."""
    rows = []
    for (param, rule), g in events.groupby(["parameter", "rule"]):
        first = g.sort_values("seq").iloc[0]
        rows.append({"parameter": param, "rule": rule, "first_seq": int(first["seq"]),
                     "first_day": first["day"], "first_wafer": int(first["wafer"]),
                     "alarm_wafers": int(g["seq"].nunique()), "alarm_share": g["seq"].nunique() / n_phase2})
    cols = ["parameter", "rule", "first_seq", "first_day", "first_wafer", "alarm_wafers", "alarm_share"]
    return pd.DataFrame(rows, columns=cols).sort_values(["first_seq", "parameter", "rule"]).reset_index(drop=True)


ALARM_DESIGNS = {  # 이름 → (σ 방식, 쓰는 규칙)
    "A. MR σ + WE1~4 + EWMA (교과서 기본)": ("mr", {"WE1", "WE2", "WE3", "WE4", "EWMA"}),
    "B. MR σ + WE1만": ("mr", {"WE1"}),
    "C. 전체 σ + WE1~4 + EWMA": ("total", {"WE1", "WE2", "WE3", "WE4", "EWMA"}),
    "D. 전체 σ + WE1만": ("total", {"WE1"}),
}


def alarm_design_table(data: pd.DataFrame, sensors: list[str], phase1_mask: np.ndarray) -> pd.DataFrame:
    """알람 설계안마다 Phase II 76장 중 알람이 하나라도 울린 웨이퍼 비율과 변수별 알람 수.
    R3-4 API는 같은 설비·항목·규칙의 Open 알람에 횟수만 더하므로 'open_alarm_streams'가 운영자가 볼 알람 수다."""
    n2 = int((~phase1_mask).sum())
    ev = {m: spc_monitor(data, sensors, phase1_mask, m)[1] for m in ("mr", "total")}
    rows = []
    for name, (method, rules) in ALARM_DESIGNS.items():
        e = ev[method][ev[method]["rule"].isin(rules)]
        per_param = e.groupby("parameter")["seq"].nunique()
        rows.append({"design": name, "sigma": method, "rules": "+".join(sorted(rules)),
                     "wafers_with_alarm": int(e["seq"].nunique()), "wafer_share": e["seq"].nunique() / n2,
                     "alarm_events": len(e), "open_alarm_streams": int(e.groupby(["parameter", "rule"]).ngroups),
                     "params_alarming": int(len(per_param)),
                     "params_alarming_over_half": int((per_param > n2 / 2).sum())})
    return pd.DataFrame(rows)


def product_alarm_table(data: pd.DataFrame, columns: list[str], method: str = "total", rules=("WE1",)) -> pd.DataFrame:
    """같은 알람 설계를 실험 당일 계측(9점)에 적용한다. 센서 알람이 제품 이상과 함께 오는지 비교하려는 것이다."""
    d = data.dropna(subset=columns).reset_index(drop=True)
    p1 = (d["lot"] <= PHASE1_LOTS).to_numpy()
    _, ev = spc_monitor(d, columns, p1, method)
    ev = ev[ev["rule"].isin(rules)]
    n2 = int((~p1).sum())
    rows = [{"parameter": c, "phase2_wafers": n2, "wafers_with_alarm": int(ev.loc[ev["parameter"] == c, "seq"].nunique()),
             "wafer_share": ev.loc[ev["parameter"] == c, "seq"].nunique() / n2} for c in columns]
    rows.append({"parameter": "any", "phase2_wafers": n2, "wafers_with_alarm": int(ev["seq"].nunique()),
                 "wafer_share": ev["seq"].nunique() / n2})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 3. 추세와 PM 시점

def trend_to_limit(lot_means: pd.DataFrame, col: str, ucl: float) -> dict:
    """로트 평균 ~ 날짜 직선 회귀. 기울기(/일), R², 마지막 로트 기준으로 UCL에 닿는 날."""
    d = pd.to_datetime(lot_means["day"])
    t = (d - d.min()).dt.days.to_numpy(float)
    y = lot_means[col].to_numpy(float)
    b, a = np.polyfit(t, y, 1)
    r2 = 1 - np.sum((y - (a + b * t)) ** 2) / np.sum((y - y.mean()) ** 2)
    cross = (ucl - a) / b if b > 0 else np.nan
    return {"parameter": col, "slope_per_day": b, "slope_per_30d": b * 30, "r2": r2, "ucl": ucl,
            "first_day": d.min().date().isoformat(), "last_day": d.max().date().isoformat(),
            "fitted_last": a + b * t[-1],
            "days_from_first_to_ucl": cross,
            "ucl_date": (d.min() + pd.Timedelta(days=round(float(cross)))).date().isoformat() if np.isfinite(cross) else ""}


# ---------------------------------------------------------------- 4. 로트 안 drift

def lot_slopes(data: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """로트마다 값 ~ 웨이퍼 순번 기울기. 평균 기울기, 95% 신뢰구간(로트 사이 변동), 로트 안 잔차 표준편차."""
    rows = []
    for col in columns:
        slopes, resid_sd = [], []
        for _, g in data.dropna(subset=[col]).groupby("lot"):
            if len(g) < 5:
                continue
            b, a = np.polyfit(g["wafer"], g[col], 1)
            slopes.append(b)
            resid_sd.append(np.std(g[col] - (a + b * g["wafer"]), ddof=2))
        s = np.array(slopes)
        sd = float(np.mean(resid_sd))
        rows.append({"parameter": col, "lots": len(s), "slope_per_wafer": s.mean(),
                     "slope_ci95": 1.96 * s.std(ddof=1) / np.sqrt(len(s)),
                     "lots_same_sign": int(max((s < 0).sum(), (s > 0).sum())),
                     "within_lot_resid_sd": sd,
                     "slope_in_sd_per_wafer": s.mean() / sd if sd > 0 else np.nan,
                     "change_wafer1_to_10": s.mean() * 9})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 5. 가상 계측 (리지 회귀, 로트 빼기 교차검증)

def ridge_fit(X: np.ndarray, y: np.ndarray, alpha: float = RIDGE_ALPHA):
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    ym = y.mean()
    beta = np.linalg.solve(Z.T @ Z + alpha * np.eye(Z.shape[1]), Z.T @ (y - ym))
    return lambda Xn: ym + ((Xn - mu) / sd) @ beta


def leave_one_lot_out(data: pd.DataFrame, target: str, columns: list[str]) -> np.ndarray:
    """로트 하나를 빼고 학습해 그 로트를 예측한다. columns가 비면 학습 평균으로 예측(기준선)."""
    pred = np.full(len(data), np.nan)
    for lot in data["lot"].unique():
        test = (data["lot"] == lot).to_numpy()
        tr = data[~test]
        if columns:
            f = ridge_fit(tr[columns].to_numpy(float), tr[target].to_numpy(float))
            pred[test] = f(data.loc[test, columns].to_numpy(float))
        else:
            pred[test] = tr[target].mean()
    return pred


VM_MODELS = {"mean": [], "wafer_index": ["wafer"], "sensors": None, "sensors_wafer_index": None}


def vm_table(data: pd.DataFrame, sensors: list[str], targets: list[str]) -> pd.DataFrame:
    rows = []
    for target in targets:
        d = data.dropna(subset=[target]).reset_index(drop=True)
        y = d[target].to_numpy()
        for name in VM_MODELS:
            cols = {"mean": [], "wafer_index": ["wafer"], "sensors": sensors, "sensors_wafer_index": sensors + ["wafer"]}[name]
            err = y - leave_one_lot_out(d, target, cols)
            rows.append({"target": target, "model": name, "n": len(d), "lots": d["lot"].nunique(),
                         "rmse": float(np.sqrt(np.mean(err ** 2))), "mae": float(np.mean(np.abs(err))),
                         "r2_cv": float(1 - np.sum(err ** 2) / np.sum((y - y.mean()) ** 2))})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 6. 내보내기와 그림

def sensor_log(data: pd.DataFrame) -> pd.DataFrame:
    """이슈 #22 형식: tool_id,group,lot_id,parameter,value,measured_at."""
    rows = []
    for _, r in data.iterrows():
        at = pd.Timestamp(r["day"]) + pd.Timedelta(hours=9) + pd.Timedelta(minutes=12 * int(r["wafer"]))
        for name, (src, scale) in EXPORT_PARAMS.items():
            rows.append({"tool_id": EXPORT_TOOL, "group": "Etch",
                         "lot_id": f"BOSCH-L{int(r['lot']):02d}-W{int(r['wafer']):02d}",
                         "parameter": name, "value": round(float(r[src]) * scale, 4),
                         "measured_at": at.strftime("%Y-%m-%dT%H:%M:%S")})
    return pd.DataFrame(rows)


def plot(data: pd.DataFrame, limits: pd.DataFrame, trend: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    plt.rcParams["font.family"] = ["Malgun Gothic", "NanumGothic", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    lim = limits.set_index(["parameter", "method"])
    p1 = data["lot"] <= PHASE1_LOTS
    x = data["seq"]
    fig, axes = plt.subplots(3, 2, figsize=(13, 10.5), sharex=True)

    def chart(ax, col, title, unit=""):
        y = data[col]
        ax.plot(x, y, "-", color="#c8d0da", lw=0.8, zorder=1)
        ax.scatter(x[p1], y[p1], s=12, color="#47546a", zorder=2, label="Phase I (한계 산정, 2로트)")
        ax.scatter(x[~p1], y[~p1], s=12, color="#0f8a9d", zorder=2, label="Phase II (감시)")
        for method, color in (("mr", "#c0392b"), ("total", "#c98200")):
            if (col, method) in lim.index:
                c, s = lim.loc[(col, method), ["center", "sigma"]]
                ax.axhline(c, color="#47546a", lw=0.8)
                lab = "±3σ (MR σ)" if method == "mr" else "±3σ (전체 σ)"
                for k in (3, -3):
                    ax.axhline(c + k * s, color=color, ls="--", lw=0.9, label=lab if k == 3 else None)
        ax.set_title(title, fontsize=11)
        if unit:
            ax.set_ylabel(unit)

    chart(axes[0, 0], "PlatenDcBias", "① Platen DC bias — 7주 동안 꾸준히 오름 (챔버 노화 추세)")
    # 추세선
    lots = data.groupby("lot").agg(seq=("seq", "mean"), day=("day", "first"))
    t = (pd.to_datetime(lots["day"]) - pd.to_datetime(lots["day"]).min()).dt.days
    axes[0, 0].plot(lots["seq"], trend["fitted_first"] + trend["slope_per_day"] * t, color="#7a4fd0", lw=1.5,
                    label=f"로트 평균 추세 {trend['slope_per_30d']:+.2f}/30일")
    chart(axes[0, 1], "Heater2Temp", "② Heater2 온도 — 날짜(로트)마다 수준이 다름: 54.0~55.0°C", "°C")
    chart(axes[1, 0], "ForeLinePressure", "③ Foreline 압력 — 로트 안에서 매번 내려감")
    chart(axes[1, 1], "HeliumBPFlow", "④ 후면 He 유량")
    ax = axes[2, 0]
    ax.scatter(x, data["selectivity"], s=12, color="#c0392b", label="89점 (2025-02 측정)")
    ax.scatter(x, data["selectivity_9"], s=12, color="#0f8a9d", label="9점 (실험 당일 측정)")
    ax.set_title("⑤ 선택비: 89점만 7/9부터 떨어짐 → 계측 출처 변경 (공정 변화 아님)", fontsize=11)
    ax = axes[2, 1]
    ax.scatter(x, data["si_etch_um"], s=12, color="#c0392b", label="89점")
    ax.scatter(x, data["si_etch_9_um"] + (data["si_etch_um"] - data["si_etch_9_um"]).mean(), s=12,
               color="#0f8a9d", label="9점 (평균 차이만큼 올려 그림)")
    ax.set_title("⑥ Si 식각 깊이 (µm): 로트마다 1번 → 10번 웨이퍼로 갈수록 얕아짐", fontsize=11)
    for a in axes.flat:
        for lot_start in data.groupby("lot")["seq"].min().iloc[1:]:
            a.axvline(lot_start - 0.5, color="#e3e8ee", lw=0.8, zorder=0)
        a.legend(fontsize=7.5, loc="best")
    for a in axes[-1]:
        a.set_xlabel("처리 순서 (웨이퍼 96장, 세로선 = 로트(날짜) 경계)")
    fig.suptitle("BOSCH 식각 실측 데이터: FDC 요약값 관리도와 계측 (Sayyed et al. 2025, Zenodo 17122442, CC BY 4.0)",
                 fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main(raw: Path = RAW, out: Path = OUT) -> dict:
    if not (raw / "Process_data.nc").exists():
        print(f"원본이 없다: {raw}. docs/scenarios/R3_FDC_SPC.md 1장의 받는 법을 보라.")
        return {}
    out.mkdir(parents=True, exist_ok=True)
    data = (load_process(raw)
            .merge(load_metrology(raw), on=["day", "wafer"], how="left")
            .merge(load_metrology9(raw), on=["day", "wafer"], how="left"))
    data.to_csv(out / "wafer_fdc_features.csv", index=False, float_format="%.6g")

    gauge = gauge_comparison(raw)
    gauge.to_csv(out / "gauge_9_vs_89.csv", index=False, float_format="%.5g")

    phase1 = (data["lot"] <= PHASE1_LOTS).to_numpy()
    n2 = int((~phase1).sum())
    sensors = [c for c in FEATURES if data.loc[phase1, c].std() > 0]
    limits, events, firsts = [], [], []
    for method in ("mr", "total"):
        lim, ev = spc_monitor(data, sensors, phase1, method)
        limits.append(lim)
        events.append(ev)
        f = first_alarms(ev, n2)
        f.insert(0, "method", method)
        firsts.append(f)
    limits = pd.concat(limits, ignore_index=True)
    limits.to_csv(out / "spc_limits.csv", index=False, float_format="%.6g")
    pd.concat(events, ignore_index=True).to_csv(out / "spc_events.csv", index=False, float_format="%.6g")
    pd.concat(firsts, ignore_index=True).to_csv(out / "spc_first_alarm.csv", index=False, float_format="%.4g")
    design = alarm_design_table(data, sensors, phase1)
    design.to_csv(out / "alarm_design.csv", index=False, float_format="%.4g")
    product = product_alarm_table(data, MET9_COLS)
    product.to_csv(out / "product_alarm_9pt.csv", index=False, float_format="%.4g")

    lot_means = data.groupby(["lot", "day", "conditioning"])[sensors + MET_COLS + MET9_COLS].mean().reset_index()
    lot_means.to_csv(out / "lot_means.csv", index=False, float_format="%.6g")
    ucl = float(limits.query("parameter == @TREND_PARAM and method == 'total'")["ucl"].iloc[0])
    trend = trend_to_limit(lot_means, TREND_PARAM, ucl)
    d = pd.to_datetime(lot_means["day"])
    t = (d - d.min()).dt.days.to_numpy(float)
    trend["fitted_first"] = float(np.polyval(np.polyfit(t, lot_means[TREND_PARAM], 1), 0))
    pd.DataFrame([trend]).to_csv(out / "trend_to_limit.csv", index=False, float_format="%.5g")

    slopes = lot_slopes(data, MET_COLS + MET9_COLS + sensors)
    slopes.to_csv(out / "within_lot_drift.csv", index=False, float_format="%.4g")
    vm = vm_table(data, sensors, ["si_etch_um", "si_etch_9_um", "selectivity", "selectivity_9"])
    vm.to_csv(out / "virtual_metrology.csv", index=False, float_format="%.4g")
    sensor_log(data).to_csv(out / "sensor_log.csv", index=False)
    plot(data, limits, trend, out / "fdc_control_charts.png")

    pd.set_option("display.width", 220)
    print(f"웨이퍼 {len(data)}장 (89점 계측 {data['si_etch_um'].notna().sum()}장, 9점 {data['si_etch_9_um'].notna().sum()}장), "
          f"FDC 변수 {len(sensors)}개")
    print(gauge.to_string(index=False))
    print(design.to_string(index=False))
    print(product.to_string(index=False))
    print(pd.DataFrame([trend]).to_string(index=False))
    print(slopes.to_string(index=False))
    print(vm.to_string(index=False))
    return {"data": data, "limits": limits, "design": design, "product": product, "trend": trend, "slopes": slopes, "vm": vm, "gauge": gauge}


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else RAW)
