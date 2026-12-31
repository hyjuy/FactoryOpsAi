"""B05 준비 · 로트 보류 규칙(D3)을 모의실험과 실측 재생으로 시험한다.

실행: python analysis/experiments/b05_hold_rule.py [--stage tune|final|sensitivity|replay]   (단계마다 약 1분)
모의실험 값은 아래 ASSUME의 가정에서 나온다. 실제 공장의 값이 아니다. 길이 단위는 정상 흔들림의 표준편차(σ)다.

루프: 합격 기준(CRITERIA)을 먼저 고정한다 -> tune 시드로 규칙을 시험하고 고친다 -> 처음 쓰는 final 시드로 한 번만 확인한다.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import simpy

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))
from params import load_params  # noqa: E402
from sim import Fab, SimConfig, summarize  # noqa: E402

AGREE = 1.5                       # σ. 측정 오차 두 번의 차이(표준편차 0.42σ)보다 넉넉히 크고 튐(6σ)보다 작다
OUT = ANALYSIS / "output" / "b05"
WARMUP_D, RUN_D = 20, 60
SEEDS = {"tune": range(1, 9), "final": range(101, 117), "sensitivity": range(201, 205)}


@dataclass(frozen=True)
class Assume:
    limit: float = 3.0            # 관리 한계 (σ)
    spec: float = 4.5             # 규격 (σ). 참값이 이 밖이면 불량
    special: float = 0.0286       # 층마다 이상이 생길 확률. 불량이 fab_params의 층당 2%가 되게 정했다
    shift: tuple = (3.0, 8.0)     # 이상이 생기면 치우치는 크기 (균등분포)
    noise: float = 0.3            # 측정 오차
    jump: float = 0.01            # 측정이 튈 확률 (잴 때마다 새로 뽑는다)
    jump_size: float = 6.0
    sensor: float = 74 / 76       # 정상이어도 센서 알람이 울리는 비율 (BOSCH 실측 R3-3)
    technicians: int = 2
    record_h: float = 2.0         # 원인 확인과 기록 (평균, 지수분포)
    approve_h: float = 0.25
    day_only: bool = False        # True면 승인자가 09~18시에만 있다
    rework_share: float = 0.75    # fab_params.yaml quality와 같다
    max_rework: int = 1


# 규칙 이름 -> (보류 조건, 보류 뒤 판정). control: 다시 재도 관리 한계 밖이면 재작업·폐기. spec: 규격 밖일 때만
# mean: spec과 같지만 두 측정이 서로 맞으면(차이 AGREE 이하) 평균으로, 맞지 않으면 재측정 값으로 판정
RULES = {"보류 안 함": (None, None), "센서 알람마다 보류": ("sensor", "spec"), "재측정 없이 바로 처분": ("product", "now"),
         "추천안 1차 (관리 한계로 처분)": ("product", "control"), "추천안 2차 (규격으로 처분)": ("product", "spec"),
         "추천안 3차 (두 번 잰 평균 + 규격)": ("product", "mean")}
BASE, FINAL = "보류 안 함", "추천안 3차 (두 번 잰 평균 + 규격)"
CRITERIA = {  # 결과를 보기 전에 고정했다. 비교 대상은 같은 시드의 "보류 안 함"
    "불량 유출이 기준의 5% 이하": lambda r, b: r.escaped <= .05 * b.escaped,
    "양품 생산량 감소 1% 이하": lambda r, b: r.good_per_day >= .99 * b.good_per_day,
    "평균 사이클 타임 증가 5% 이하": lambda r, b: r.cycle_h <= 1.05 * b.cycle_h,
    "납기 준수율 감소 2%p 이하": lambda r, b: r.on_time >= b.on_time - .02,
    "규격 안 로트의 잘못된 처분 0.1% 이하": lambda r, b: r.wrong_disposal_pct <= .1,
    "보류 절차 위반 0건": lambda r, b: r.violations == 0,
}


class HoldFab(Fab):
    def __init__(self, params, cfg, rule: str, a: Assume):
        super().__init__(params, cfg)
        self.trigger, self.judge = RULES[rule]
        self.a = a
        self.techs, self.manager = simpy.Resource(self.env, a.technicians), simpy.Resource(self.env, 1)
        self.state, self.audit, self.bad_layers = {}, [], {}
        self.inspected = self.wrong = 0

    def rng_for(self, lot, layer, attempt, use):
        """로트·층·시도마다 따로 뽑아, 규칙이 달라도 같은 로트에는 같은 운이 간다."""
        return np.random.default_rng([self.cfg.seed, 15485863, lot.id, layer, attempt, use])

    def measure(self, true, rng):
        return true + rng.normal(0, self.a.noise) + (self.a.jump_size * rng.choice([-1, 1]) if rng.random() < self.a.jump else 0.)

    def finished(self, lot, tool_id=""):
        if self.route[lot.step] != "Metrology":
            return super().finished(lot, tool_id)
        a, layer = self.a, lot.step // self.steps_per_layer
        waiting = self.state.pop(lot.id, None)
        if waiting:      # 재측정이 끝났다
            true, attempt, first = waiting
            value = self.measure(true, self.rng_for(lot, layer, attempt, 1))
            if self.judge == "mean" and abs(value - first) <= AGREE:
                value = (value + first) / 2
            self.log(lot, "remeasure", "metrology")
            self.env.process(self.settle(lot, layer, attempt, true, value))
            return
        attempt = lot.reworks.get(layer, 0)
        rng = self.rng_for(lot, layer, attempt, 0)
        special, size, sign, sensor = rng.random() < a.special, rng.uniform(*a.shift), rng.choice([-1, 1]), rng.random() < a.sensor
        true = rng.normal() + special * size * sign
        value = self.measure(true, rng)
        self.inspected += self.in_window()
        out = abs(value) > a.limit
        if self.trigger is None or not (out or (self.trigger == "sensor" and (sensor or special))):
            return self.release(lot, layer, true)
        if self.judge == "now":
            return self.dispose(lot, layer, attempt, true)
        self.log(lot, "hold", "system")
        self.state[lot.id] = (true, attempt, value)
        self.arrive(lot)             # 같은 계측 단계에 다시 줄을 선다. 재측정도 계측기 시간을 쓴다

    def settle(self, lot, layer, attempt, true, value):
        a, rng = self.a, self.rng_for(lot, layer, attempt, 2)
        with self.techs.request() as r:
            yield r
            yield self.env.timeout(rng.exponential(a.record_h) * 60)
            self.log(lot, "record", "technician")
        with self.manager.request() as r:
            yield r
            clock = self.env.now % 1440
            if a.day_only and not 540 <= clock < 1080:
                yield self.env.timeout((540 - clock) % 1440)
            yield self.env.timeout(a.approve_h * 60)
        if abs(value) > (a.limit if self.judge == "control" else a.spec):
            self.log(lot, "dispose", "manager")
            self.dispose(lot, layer, attempt, true)
        else:
            self.log(lot, "release", "manager")
            self.release(lot, layer, true)

    def release(self, lot, layer, true):
        self.bad_layers.setdefault(lot.id, set())
        if abs(true) > self.a.spec:
            self.bad_layers[lot.id].add(layer)
        super().finished(lot)

    def dispose(self, lot, layer, attempt, true):
        self.wrong += self.in_window() and abs(true) <= self.a.spec
        if attempt < self.a.max_rework and self.rng_for(lot, layer, attempt, 3).random() < self.a.rework_share:
            lot.reworks[layer] = attempt + 1
            lot.step -= 1            # 계측 바로 앞의 식각
            self.arrive(lot)
        else:
            lot.scrapped = True
            self._leave(lot)

    def log(self, lot, event, who):
        self.audit.append((lot.id, lot.step, event, who, self.env.now))

    def in_window(self):
        return self.env.now >= self.cfg.warmup_min


def violations(audit, lot_log) -> int:
    """보류된 로트가 풀리기 전에 다른 단계로 갔거나, 재측정·기록 없이 또는 관리자가 아닌 사람이 푼 횟수."""
    bad, open_, spans = 0, {}, {}
    for lot, step, event, who, t in audit:
        if event == "hold":
            open_[lot] = (t, step, set())
        elif event in ("release", "dispose"):
            start, step0, seen = open_.pop(lot, (t, step, set()))
            bad += not {"remeasure", "record"} <= seen or who != "manager"
            spans.setdefault(lot, []).append((start, t, step0))
        elif lot in open_:
            open_[lot][2].add(event)
    for lot, (start, step0, _) in open_.items():
        spans.setdefault(lot, []).append((start, np.inf, step0))
    for lot, step, *_, began, _end, _batch in lot_log:
        bad += any(s <= began < e and step != step0 for s, e, step0 in spans.get(lot.id, ()))
    return bad


def run(params, rule: str, seed: int, a: Assume = Assume()) -> dict:
    fab = HoldFab(params, SimConfig(seed=seed, warmup_h=WARMUP_D * 24, run_h=RUN_D * 24, log_lots=True), rule, a).run()
    s, w0 = summarize(fab), fab.cfg.warmup_min
    done = [x for x in fab.lots if x.finish is not None and x.finish >= w0 and not x.scrapped]
    escaped = sum(bool(fab.bad_layers.get(x.id)) for x in done)
    start, hours = {}, []
    for lot, _, event, _, t in fab.audit:
        if event == "hold":
            start[lot] = t
        elif event in ("release", "dispose"):
            began = start.pop(lot)
            if began >= w0:
                hours.append((t - began) / 60)
    balance = len(fab.lots) - sum(x.finish is not None for x in fab.lots) - fab.wip
    return {"rule": rule, "seed": seed, "good_per_day": (len(done) - escaped) / RUN_D, "escaped": escaped, "scrapped": s.lots_scrapped,
            "cycle_h": s.cycle_time_h, "on_time": s.on_time_rate, "wip": s.wip, "holds_per_day": sum(e == "hold" and t >= w0 for _, _, e, _, t in fab.audit) / RUN_D,
            "hold_h": np.mean(hours) if hours else 0., "wrong_disposal_pct": 100 * fab.wrong / fab.inspected,
            "violations": violations(fab.audit, fab.lot_log) + abs(balance)}


def judge(d: pd.DataFrame) -> pd.DataFrame:
    m = d.groupby("rule", sort=False).mean(numeric_only=True)
    return pd.DataFrame({r: {c: bool(f(m.loc[r], m.loc[BASE])) for c, f in CRITERIA.items()} for r in m.index if r != BASE}).T


def replay() -> pd.DataFrame:
    """BOSCH 실측: 첫 2로트로 관리 한계(평균 ± 3σ)를 만들고 뒤의 로트를 판정한다."""
    o = ANALYSIS / "output"
    d = pd.read_csv(o / "r3_fdc/wafer_fdc_features.csv")
    e = pd.read_csv(o / "e2/wafers.csv")
    e["day"], e["wafer"] = e.experiment_key.str[:10], e.experiment_key.str[-2:].astype(int)
    e["selectivity_fixed"] = e.si_etch_fixed_um / e.oxide_etch_fixed_um
    s = pd.read_csv(o / "e3/attempts.csv")
    s = (~s.ok).groupby([s.day, s.wafer]).sum().rename("failed").reset_index()
    d = d.merge(e[["day", "wafer", "selectivity_fixed"]], on=["day", "wafer"], how="left").merge(s, on=["day", "wafer"])
    base, rows = d.lot <= 2, []
    for name, c in (("선택비, 89점 측정 그대로", "selectivity"), ("선택비, 당일 9점 측정", "selectivity_9"), ("선택비, 89점을 고친 값", "selectivity_fixed"),
                    ("실리콘 깊이, 당일 9점", "si_etch_9_um"), ("산화막 식각, 당일 9점", "oxide_etch_9_um")):
        m, sd = d[c][base].mean(), d[c][base].std()
        x = d[~base & d[c].notna()]
        hit = (x[c] - m).abs() > 3 * sd
        rows.append({"value": name, "wafers": len(x), "held_wafers": int(hit.sum()), "lots": x.lot.nunique(), "held_lots": x.lot[hit].nunique()})
    rows.append({"value": "경고만: 점화 2회 이상 실패", "wafers": int((~base).sum()), "held_wafers": int((d.failed[~base] >= 2).sum()),
                 "lots": d.lot[~base].nunique(), "held_lots": d.lot[~base & (d.failed >= 2)].nunique()})
    return pd.DataFrame(rows)


SENSITIVITY = {"기본": {}, "승인자가 낮에만 있음": {"day_only": True}, "기록 4시간": {"record_h": 4.}, "정비 담당 1명": {"technicians": 1},
               "측정이 5% 튐": {"jump": .05}, "규격 4σ": {"spec": 4.}, "규격 6σ": {"spec": 6.}, "이상 발생 2배": {"special": .0572}}


def main(stage: str, out: Path = OUT) -> bool:
    out.mkdir(parents=True, exist_ok=True)
    if stage == "replay":
        t = replay()
        t.to_csv(out / "replay.csv", index=False)
        print(t.to_string(index=False))
        return True
    params = load_params()
    if stage == "sensitivity":
        rows = []
        for name, change in SENSITIVITY.items():
            d = pd.DataFrame([run(params, r, s, Assume(**change)) for r in (BASE, FINAL) for s in SEEDS[stage]])
            v = judge(d).loc[FINAL]
            m = d.groupby("rule").mean(numeric_only=True)
            rows.append({"case": name, "pass": bool(v.all()), "failed": ", ".join(v.index[~v]), **m.loc[FINAL].drop("seed").to_dict(), "base_cycle_h": m.loc[BASE, "cycle_h"],
                         "base_on_time": m.loc[BASE, "on_time"], "base_good_per_day": m.loc[BASE, "good_per_day"], "base_escaped": m.loc[BASE, "escaped"]})
        t = pd.DataFrame(rows)
        t.to_csv(out / "sensitivity.csv", index=False, float_format="%.5g")
        print(t.round(3).to_string(index=False))
        return bool(t["pass"].iloc[0])
    rules = [r for r in RULES if stage == "tune" or RULES[r][0] != "sensor"]  # 센서 규칙은 tune에서 공장이 멈춰 final에서는 뺀다
    d = pd.DataFrame([run(params, r, s) for r in rules for s in SEEDS[stage]])
    v = judge(d)
    d.to_csv(out / f"{stage}_runs.csv", index=False, float_format="%.5g")
    v.to_csv(out / f"{stage}_criteria.csv")
    print(d.groupby("rule", sort=False).mean(numeric_only=True).drop(columns="seed").round(3).to_string(), "\n", v.T.to_string(), sep="\n")
    return bool(v.loc[FINAL].all())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--stage", choices=["tune", "final", "sensitivity", "replay"], default="tune")
    sys.exit(0 if main(p.parse_args().stage) else 1)
