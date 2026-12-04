"""R4-2: 클린룸 레이아웃 모델 — 설비 크기와 정비 공간으로 베이를 만들고, 면적·증설 여유·배치 규칙·유틸리티를 계산한다.

구조 (bay/chase, spine):
    가운데 interbay 통로(spine)를 x 방향으로 두고, 위(north)·아래(south)에 공정별 베이를 붙인다.
    베이 하나 = [설비 줄 | 작업 통로(aisle) | 설비 줄]. 설비 앞은 통로, 뒤는 chase(정비 공간 + 배관·덕트).
    이웃한 베이는 chase 하나를 나눠 쓰고, 양쪽 끝에도 chase가 있다.

    베이 폭(x)   = 줄 수 × 설비 깊이 + aisle            (설비가 1대면 줄 1개)
    베이 길이(y) = 입구 + 한 줄 대수 × 설비 폭 + (한 줄 대수 - 1) × 옆 간격 + 끝 여유
    클린룸 x     = max(north, south) 각각 Σ 베이 폭 + (베이 수 + 1) × chase
    클린룸 y     = north 최대 베이 길이 + spine + south 최대 베이 길이

설비 대수는 fab_params.yaml, 크기와 통로 폭은 layout_params.yaml (모두 가정값, 범위로 민감도를 본다).

실행 (저장소 루트에서): python analysis/experiments/r4_layout.py
결과: analysis/output/r4_layout/ (배치도·단면도 SVG, 베이·면적·민감도·유틸리티·subfab CSV). 몇 초.
"""
from __future__ import annotations

import copy
import itertools
import math
import sys
from pathlib import Path

import pandas as pd
import yaml

ANALYSIS_DIR = Path(__file__).resolve().parents[1]
if str(ANALYSIS_DIR) not in sys.path:
    sys.path.insert(0, str(ANALYSIS_DIR))

from params import load_params  # noqa: E402

LAYOUT_PATH = ANALYSIS_DIR / "layout_params.yaml"
OUT_DIR = ANALYSIS_DIR / "output" / "r4_layout"

COLORS = {"Clean": "#7a4fd0", "Deposition": "#2a9d8f", "Photo": "#d1495b", "Etch": "#e07a1f", "Metrology": "#5f6b7a"}
KOREAN = {"Clean": "세정", "Deposition": "증착", "Photo": "포토", "Etch": "식각", "Metrology": "계측"}
SUBFAB_LABELS = {"dry_pump": "펌프", "chiller": "칠러", "rf_generator": "RF", "local_scrubber": "스크러버",
                 "chemical_unit": "약액"}


def load_layout(path: str | Path = LAYOUT_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------- 기하 계산

def bay_geometry(n_tools: int, tool: dict, structure: dict) -> dict:
    """설비 n대(증설 빈자리 포함)가 들어가는 베이 하나의 폭·길이."""
    if n_tools < 1:
        raise ValueError("베이에는 설비가 1대 이상 있어야 한다")
    rows = 1 if n_tools == 1 else 2
    per_row = math.ceil(n_tools / rows)
    width = rows * tool["depth_m"] + structure["aisle_width_m"]
    length = (structure["bay_entry_m"] + per_row * tool["width_m"]
              + (per_row - 1) * structure["side_gap_m"] + structure["bay_end_m"])
    return {"rows": rows, "per_row": per_row, "width_m": width, "length_m": length}


def tool_counts(fab: dict, layout: dict, include_reserve: bool = True) -> dict[str, dict]:
    out = {}
    for side in ("north", "south"):
        for g in layout["bays"][side]:
            reserve = layout.get("reserve", {}).get(g, 0) if include_reserve else 0
            out[g] = {"installed": fab["groups"][g]["tools"], "reserve": reserve}
    return out


def build_layout(fab: dict, layout: dict, include_reserve: bool = True) -> dict:
    """베이·설비 사각형 좌표와 클린룸 크기. 좌표: x는 spine 방향(왼→오), y는 위에서 아래 (north가 위)."""
    st = layout["structure"]
    counts = tool_counts(fab, layout, include_reserve)
    sides = {}
    for side in ("north", "south"):
        bays = []
        x = st["chase_width_m"]
        for g in layout["bays"][side]:
            c = counts[g]
            geo = bay_geometry(c["installed"] + c["reserve"], layout["tools"][g], st)
            bays.append({"group": g, "side": side, "x0": x, **geo, **c})
            x += geo["width_m"] + st["chase_width_m"]
        sides[side] = {"bays": bays, "x_m": x, "max_length_m": max(b["length_m"] for b in bays)}

    x_total = max(sides["north"]["x_m"], sides["south"]["x_m"])
    h_north = sides["north"]["max_length_m"]
    spine_y0, spine_y1 = h_north, h_north + st["spine_width_m"]
    y_total = spine_y1 + sides["south"]["max_length_m"]

    tools = []
    bays = []
    for side in ("north", "south"):
        for b in sides[side]["bays"]:
            # 베이 입구는 spine 쪽. north 베이는 spine 위로 자라고, south 베이는 아래로 자란다.
            if side == "north":
                b["y0"], b["y1"] = spine_y0 - b["length_m"], spine_y0
            else:
                b["y0"], b["y1"] = spine_y1, spine_y1 + b["length_m"]
            t = layout["tools"][b["group"]]
            n = b["installed"] + b["reserve"]
            for i in range(n):
                row, slot = (i % b["rows"], i // b["rows"])
                # 왼쪽 줄은 x0부터(뒤가 왼쪽 chase), 오른쪽 줄은 오른쪽 chase에 등을 댄다
                tx = b["x0"] if row == 0 else b["x0"] + b["width_m"] - t["depth_m"]
                along = st["bay_entry_m"] + slot * (t["width_m"] + st["side_gap_m"])
                ty = (spine_y0 - along - t["width_m"]) if side == "north" else (spine_y1 + along)
                tools.append({"group": b["group"], "index": i + 1, "status": "installed" if i < b["installed"] else "reserve",
                              "x": tx, "y": ty, "w": t["depth_m"], "h": t["width_m"], "row": row,
                              "faces": "right" if row == 0 else "left"})
            bays.append(b)
    return {"x_m": x_total, "y_m": y_total, "spine_y0": spine_y0, "spine_y1": spine_y1,
            "structure": st, "bays": bays, "tools": tools, "include_reserve": include_reserve}


def area_summary(lay: dict) -> dict:
    st = lay["structure"]
    total = lay["x_m"] * lay["y_m"]
    tool_area = sum(t["w"] * t["h"] for t in lay["tools"])
    installed_area = sum(t["w"] * t["h"] for t in lay["tools"] if t["status"] == "installed")
    bay_area = sum(b["width_m"] * b["length_m"] for b in lay["bays"])
    spine_area = lay["x_m"] * st["spine_width_m"]
    chase_area = 0.0
    for side in ("north", "south"):
        bays = [b for b in lay["bays"] if b["side"] == side]
        # 각 chase의 길이는 양옆 베이 중 긴 쪽 (끝 chase는 붙은 베이 길이)
        lengths = [b["length_m"] for b in bays]
        for i in range(len(bays) + 1):
            neighbours = lengths[max(0, i - 1): i + 1]
            chase_area += st["chase_width_m"] * max(neighbours)
    unused = total - bay_area - spine_area - chase_area
    return {"x_m": lay["x_m"], "y_m": lay["y_m"], "cleanroom_m2": total, "bay_m2": bay_area, "chase_m2": chase_area,
            "spine_m2": spine_area, "unused_m2": unused, "tool_footprint_m2": tool_area,
            "installed_footprint_m2": installed_area, "tool_share": tool_area / total,
            "tools_installed": sum(t["status"] == "installed" for t in lay["tools"]),
            "tools_reserve": sum(t["status"] == "reserve" for t in lay["tools"])}


def adjacency_violations(lay: dict, layout: dict) -> list[dict]:
    """같은 쪽에서 바로 옆(chase를 나눠 쓰는) 베이끼리 avoid_adjacent 규칙을 어기는지."""
    out = []
    for side in ("north", "south"):
        order = [b["group"] for b in sorted((b for b in lay["bays"] if b["side"] == side), key=lambda b: b["x0"])]
        for a, b in zip(order, order[1:]):
            for rule in layout.get("avoid_adjacent", []):
                if {a, b} == {rule["a"], rule["b"]}:
                    out.append({"side": side, "a": a, "b": b, "reason": rule["reason"]})
    return out


def with_extremes(layout: dict, which: str) -> dict:
    """설비 크기와 통로 폭을 모두 범위의 min 또는 max로 바꾼 복사본."""
    idx = {"min": 0, "max": 1}[which]
    lay = copy.deepcopy(layout)
    for k, rng in lay["structure"].get("ranges", {}).items():
        lay["structure"][k] = rng[idx]
    for t in lay["tools"].values():
        for k, rng in t.get("ranges", {}).items():
            t[k] = rng[idx]
    return lay


def sensitivity_table(fab: dict, layout: dict) -> pd.DataFrame:
    rows = []
    for case, reserve in itertools.product(("min", "base", "max"), (False, True)):
        lay_params = layout if case == "base" else with_extremes(layout, case)
        s = area_summary(build_layout(fab, lay_params, include_reserve=reserve))
        rows.append({"case": case, "reserve": reserve, **{k: s[k] for k in
                     ("x_m", "y_m", "cleanroom_m2", "tool_footprint_m2", "tool_share")}})
    df = pd.DataFrame(rows)
    a = layout["assumed_cleanroom"]
    df["vs_assumed_m2"] = df["cleanroom_m2"] - a["x_m"] * a["y_m"]
    return df


def reserve_variants(fab: dict, layout: dict) -> pd.DataFrame:
    """증설 자리를 그룹별로 하나씩 잡을 때 면적이 얼마나 느나 (크기 min·base·max). 어느 증설이 공간을 먹는지 본다."""
    rows = []
    for case in ("min", "base", "max"):
        lay_params = layout if case == "base" else with_extremes(layout, case)
        base_area = area_summary(build_layout(fab, lay_params, include_reserve=False))["cleanroom_m2"]
        variants = [("없음", {})] + [(g, {g: n}) for g, n in layout.get("reserve", {}).items()] + \
            [("전부", dict(layout.get("reserve", {})))]
        for name, res in variants:
            lp = copy.deepcopy(lay_params)
            lp["reserve"] = res
            area = area_summary(build_layout(fab, lp))["cleanroom_m2"]
            rows.append({"case": case, "reserve": name, "cleanroom_m2": area, "added_m2": area - base_area})
    return pd.DataFrame(rows)


def subfab_table(fab: dict, layout: dict) -> pd.DataFrame:
    rows = []
    counts = tool_counts(fab, layout, include_reserve=True)
    for g, units in layout["subfab"].items():
        for unit, per_tool in units.items():
            rows.append({"group": g, "unit": unit, "per_tool": per_tool,
                         "installed_total": per_tool * counts[g]["installed"],
                         "with_reserve_total": per_tool * (counts[g]["installed"] + counts[g]["reserve"])})
    return pd.DataFrame(rows)


def utilities_table(layout: dict) -> pd.DataFrame:
    df = pd.DataFrame(layout["utilities"]).T
    df.index.name = "group"
    return df.reset_index()


def chase_utilities(lay: dict, layout: dict) -> pd.DataFrame:
    """chase마다 양옆 베이가 요구하는 배기·배수·공정 가스 종류. chase에 무엇이 지나가야 하는지 본다."""
    rows = []
    util = layout["utilities"]
    for side in ("north", "south"):
        order = [b["group"] for b in sorted((b for b in lay["bays"] if b["side"] == side), key=lambda b: b["x0"])]
        for i in range(len(order) + 1):
            groups = order[max(0, i - 1): i + 1]
            rows.append({"side": side, "chase": i + 1, "serves": " + ".join(groups),
                         "exhaust": " / ".join(util[g]["exhaust"] for g in groups),
                         "drain": " / ".join(util[g]["drain"] for g in groups if util[g]["drain"] != "-") or "-",
                         "process_gas": " / ".join(util[g]["process_gas"] for g in groups
                                                   if util[g]["process_gas"] != "-") or "-"})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 그림 (SVG)

def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def svg_plan(lay: dict, layout: dict, scale: float = 16.0) -> str:
    st = lay["structure"]
    m = 40  # 여백(px)
    W, H = lay["x_m"] * scale + 2 * m, lay["y_m"] * scale + 2 * m + 90
    p = lambda v: v * scale  # noqa: E731
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" font-family="sans-serif">',
           '<defs><pattern id="g" width="16" height="16" patternUnits="userSpaceOnUse">'
           '<path d="M16 0H0V16" fill="none" stroke="#e3e7ec" stroke-width="0.6"/></pattern>'
           '<pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
           '<line x1="0" y1="0" x2="0" y2="6" stroke="#c9d0d8" stroke-width="2"/></pattern></defs>',
           f'<rect width="{W:.0f}" height="{H:.0f}" fill="#fff"/>',
           f'<g transform="translate({m},{m + 30})">',
           f'<rect x="0" y="0" width="{p(lay["x_m"]):.1f}" height="{p(lay["y_m"]):.1f}" fill="url(#g)" stroke="#1c2330" stroke-width="2"/>']
    s = area_summary(lay)
    title = (f'클린룸 {lay["x_m"]:.1f}m × {lay["y_m"]:.1f}m ≈ {s["cleanroom_m2"]:,.0f}㎡ · 설비 {s["tools_installed"]}대'
             f' + 증설 자리 {s["tools_reserve"]}개 (가정값, 격자 1칸 = 1m)')
    out.append(f'<text x="0" y="-16" font-size="14" font-weight="700" fill="#1c2330">{_esc(title)}</text>')
    # chase (빗금) — 베이 사이 전체 높이로 그린 뒤 베이를 위에 덮는다
    for side in ("north", "south"):
        y0, y1 = (0, lay["spine_y0"]) if side == "north" else (lay["spine_y1"], lay["y_m"])
        out.append(f'<rect x="0" y="{p(y0):.1f}" width="{p(lay["x_m"]):.1f}" height="{p(y1 - y0):.1f}" fill="url(#hatch)"/>')
    # spine
    out.append(f'<rect x="0" y="{p(lay["spine_y0"]):.1f}" width="{p(lay["x_m"]):.1f}" height="{p(st["spine_width_m"]):.1f}"'
               ' fill="#e8f0fd" stroke="#2f6fdb" stroke-width="1.5"/>')
    out.append(f'<text x="{p(lay["x_m"]) / 2:.1f}" y="{p(lay["spine_y0"] + st["spine_width_m"] / 2) + 5:.1f}" font-size="13"'
               f' text-anchor="middle" font-weight="700" fill="#2f6fdb">interbay 통로 (spine) {st["spine_width_m"]:g}m · OHT 순환</text>')
    for b in lay["bays"]:
        c = COLORS[b["group"]]
        out.append(f'<rect x="{p(b["x0"]):.1f}" y="{p(b["y0"]):.1f}" width="{p(b["width_m"]):.1f}" height="{p(b["length_m"]):.1f}"'
                   f' fill="{c}" fill-opacity="0.07" stroke="{c}" stroke-width="1.5"/>')
        # 작업 통로
        ax0 = b["x0"] + layout["tools"][b["group"]]["depth_m"]   # 통로는 왼쪽 줄 바로 오른쪽
        out.append(f'<rect x="{p(ax0):.1f}" y="{p(b["y0"]):.1f}" width="{p(st["aisle_width_m"]):.1f}" height="{p(b["length_m"]):.1f}"'
                   f' fill="#fff" fill-opacity="0.8"/>')
        # 이름은 베이 끝 여유(bay_end) 띠 안에 쓴다 (north는 위쪽 끝, south는 아래쪽 끝)
        label_y = b["y0"] + st["bay_end_m"] * 0.8 if b["side"] == "north" else b["y1"] - st["bay_end_m"] * 0.2
        out.append(f'<text x="{p(b["x0"] + b["width_m"] / 2):.1f}" y="{p(label_y):.1f}" font-size="11" font-weight="700"'
                   f' text-anchor="middle" fill="{c}">{KOREAN[b["group"]]} 베이 {b["width_m"]:.1f}×{b["length_m"]:.1f}m</text>')
    for t in lay["tools"]:
        c = COLORS[t["group"]]
        dash = ' stroke-dasharray="5 3" fill-opacity="0.15"' if t["status"] == "reserve" else ' fill-opacity="0.55"'
        out.append(f'<rect x="{p(t["x"]):.1f}" y="{p(t["y"]):.1f}" width="{p(t["w"]):.1f}" height="{p(t["h"]):.1f}" rx="3"'
                   f' fill="{c}" stroke="{c}" stroke-width="1.5"{dash}/>')
        # 로드 포트(설비 앞면, 통로 쪽)
        fx = t["x"] + t["w"] - 0.35 if t["faces"] == "right" else t["x"]
        out.append(f'<rect x="{p(fx):.1f}" y="{p(t["y"] + 0.3):.1f}" width="{p(0.35):.1f}" height="{p(t["h"] - 0.6):.1f}" fill="#1c2330"'
                   f' fill-opacity="{0.25 if t["status"] == "reserve" else 0.7}"/>')
        name = f'{KOREAN[t["group"]]}{t["index"]}' + (" (증설)" if t["status"] == "reserve" else "")
        out.append(f'<text x="{p(t["x"] + t["w"] / 2):.1f}" y="{p(t["y"] + t["h"] / 2) + 4:.1f}" font-size="10.5"'
                   f' text-anchor="middle" fill="#1c2330">{_esc(name)}</text>')
    # 기존 가정 면적 (점선)
    a = layout["assumed_cleanroom"]
    out.append(f'<rect x="0" y="0" width="{p(a["x_m"]):.1f}" height="{p(a["y_m"]):.1f}" fill="none" stroke="#999"'
               ' stroke-width="1" stroke-dasharray="2 4"/>')
    legend_y = p(lay["y_m"]) + 24
    out.append(f'<text x="0" y="{legend_y:.1f}" font-size="11.5" fill="#5f6b7a">빗금 = chase (설비 뒤 정비 공간, 배관·덕트) ·'
               ' 진한 띠 = 로드 포트 (설비 앞, 작업 통로 쪽) · 점선 상자 = 증설 자리</text>')
    out.append(f'<text x="0" y="{legend_y + 17:.1f}" font-size="11.5" fill="#5f6b7a">회색 점선 = 기존 가정 면적'
               f' {a["x_m"]:g}×{a["y_m"]:g}m (plan-overview.html)</text>')
    legend_y += 17
    viol = adjacency_violations(lay, layout)
    msg = "배치 규칙 위반 없음 (포토 베이는 진동·오염원 베이와 이웃하지 않음)" if not viol else \
        "배치 규칙 위반: " + "; ".join(f'{v["a"]}–{v["b"]}' for v in viol)
    out.append(f'<text x="0" y="{legend_y + 18:.1f}" font-size="11.5" fill="{"#2a9d8f" if not viol else "#d1495b"}">{_esc(msg)}</text>')
    out.append("</g></svg>")
    return "\n".join(out)


def svg_section(fab: dict, layout: dict, scale: float = 18.0) -> str:
    """그룹별 베이 단면 (chase | 설비 | 통로 | 설비 | chase). 가로는 축척, 높이는 개념도."""
    st = layout["structure"]
    groups = layout["bays"]["north"] + layout["bays"]["south"]
    counts = tool_counts(fab, layout)
    fab_h, subfab_h = 120, 110   # px, 개념 높이
    panels = []
    x = 0.0
    for g in groups:
        t = layout["tools"][g]
        n = counts[g]["installed"] + counts[g]["reserve"]
        rows = 1 if n == 1 else 2
        w = (rows * t["depth_m"] + st["aisle_width_m"] + 2 * st["chase_width_m"]) * scale
        panels.append((g, x, w, rows))
        x += w + 30
    W, H = x + 40, fab_h + subfab_h + 140
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" font-family="sans-serif">',
           f'<rect width="{W:.0f}" height="{H:.0f}" fill="#fff"/>',
           '<text x="20" y="24" font-size="14" font-weight="700" fill="#1c2330">베이 단면: 위는 클린룸(FAB), 아래는 subfab'
           ' · 가로는 축척(가정 크기), 높이는 개념도</text>', '<g transform="translate(20,60)">']
    for g, x0, w, rows in panels:
        c = COLORS[g]
        t = layout["tools"][g]
        cw, tw, aw = st["chase_width_m"] * scale, t["depth_m"] * scale, st["aisle_width_m"] * scale
        out.append(f'<text x="{x0 + w / 2:.1f}" y="-10" font-size="12.5" font-weight="700" text-anchor="middle" fill="{c}">'
                   f'{KOREAN[g]} ({g})</text>')
        # 천장 FFU, 바닥(와플 슬래브)
        out.append(f'<rect x="{x0:.1f}" y="0" width="{w:.1f}" height="8" fill="#dfe8f5"/>')
        out.append(f'<rect x="{x0:.1f}" y="{fab_h:.1f}" width="{w:.1f}" height="6" fill="#9aa5b3"/>')
        out.append(f'<rect x="{x0:.1f}" y="0" width="{w:.1f}" height="{fab_h + subfab_h + 6:.1f}" fill="none" stroke="#9aa5b3"/>')
        # chase 2개
        for cx in (x0, x0 + w - cw):
            out.append(f'<rect x="{cx:.1f}" y="8" width="{cw:.1f}" height="{fab_h - 8:.1f}" fill="#eef1f4"/>')
            out.append(f'<text x="{cx + cw / 2:.1f}" y="{fab_h - 8:.1f}" font-size="9.5" text-anchor="middle" fill="#5f6b7a">chase</text>')
        # 설비와 통로
        tx = [x0 + cw] if rows == 1 else [x0 + cw, x0 + cw + tw + aw]
        for i, txx in enumerate(tx):
            out.append(f'<rect x="{txx:.1f}" y="{fab_h - 70:.1f}" width="{tw:.1f}" height="70" rx="3" fill="{c}" fill-opacity="0.5"'
                       f' stroke="{c}"/>')
        ax = x0 + cw + tw
        out.append(f'<text x="{ax + aw / 2:.1f}" y="{fab_h - 8:.1f}" font-size="9.5" text-anchor="middle" fill="#5f6b7a">통로</text>')
        out.append(f'<line x1="{ax + 4:.1f}" y1="22" x2="{ax + aw - 4:.1f}" y2="22" stroke="#2f6fdb" stroke-width="3"/>')
        out.append(f'<text x="{ax + aw / 2:.1f}" y="36" font-size="9" text-anchor="middle" fill="#2f6fdb">OHT</text>')
        # subfab 지원 설비 (설비 1대 기준)
        units = [(SUBFAB_LABELS[k], v) for k, v in layout["subfab"][g].items() if v > 0]
        uy = fab_h + 20
        for label, v in units:
            out.append(f'<rect x="{x0 + cw:.1f}" y="{uy:.1f}" width="{min(w - 2 * cw, 18 * v + 54):.1f}" height="16" rx="3"'
                       ' fill="#fff4dc" stroke="#c98200"/>')
            out.append(f'<text x="{x0 + cw + 5:.1f}" y="{uy + 12:.1f}" font-size="9.5" fill="#1c2330">{label} ×{v}</text>')
            uy += 20
        out.append(f'<text x="{x0 + w / 2:.1f}" y="{fab_h + subfab_h - 4:.1f}" font-size="9.5" text-anchor="middle"'
                   ' fill="#5f6b7a">subfab (설비 1대당)</text>')
        env = layout["utilities"][g]["environment"]
        out.append(f'<text x="{x0:.1f}" y="{fab_h + subfab_h + 26:.1f}" font-size="9.5" fill="#1c2330">'
                   f'{_esc(env[:28] + ("…" if len(env) > 28 else ""))}</text>')
    out.append("</g></svg>")
    return "\n".join(out)


# ---------------------------------------------------------------- 실행

def bays_table(lay: dict) -> pd.DataFrame:
    return pd.DataFrame([{k: b[k] for k in ("side", "group", "installed", "reserve", "rows", "per_row",
                                              "width_m", "length_m", "x0", "y0")} for b in lay["bays"]])


def main() -> None:
    fab = load_params()
    layout = load_layout()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lay = build_layout(fab, layout, include_reserve=True)

    (OUT_DIR / "layout_plan.svg").write_text(svg_plan(lay, layout), encoding="utf-8")
    (OUT_DIR / "layout_section.svg").write_text(svg_section(fab, layout), encoding="utf-8")
    bays_table(lay).round(2).to_csv(OUT_DIR / "bays.csv", index=False, encoding="utf-8")

    summ = []
    for reserve in (False, True):
        s = area_summary(build_layout(fab, layout, include_reserve=reserve))
        summ.append({"reserve": reserve, **s})
    pd.DataFrame(summ).round(3).to_csv(OUT_DIR / "area_summary.csv", index=False, encoding="utf-8")
    sens = sensitivity_table(fab, layout).round(3)
    sens.to_csv(OUT_DIR / "area_sensitivity.csv", index=False, encoding="utf-8")
    rv = reserve_variants(fab, layout).round(1)
    rv.to_csv(OUT_DIR / "reserve_variants.csv", index=False, encoding="utf-8")
    utilities_table(layout).to_csv(OUT_DIR / "utilities.csv", index=False, encoding="utf-8")
    chase_utilities(lay, layout).to_csv(OUT_DIR / "chase_utilities.csv", index=False, encoding="utf-8")
    subfab_table(fab, layout).to_csv(OUT_DIR / "subfab_units.csv", index=False, encoding="utf-8")
    viol = adjacency_violations(lay, layout)

    print(pd.DataFrame(summ)[["reserve", "x_m", "y_m", "cleanroom_m2", "tool_footprint_m2", "tool_share", "unused_m2"]]
          .round(2).to_string(index=False))
    print()
    print(sens.to_string(index=False))
    print()
    print(rv.to_string(index=False))
    print()
    print("배치 규칙 위반:", viol or "없음")
    print(f"결과: {OUT_DIR}")


if __name__ == "__main__":
    main()
