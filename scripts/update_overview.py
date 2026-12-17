"""Build selected plan overview sections from tracked OES summaries and Git evidence."""
import argparse
import csv
import json
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "overview-data"
PAGE = ROOT / "docs" / "plan-overview.html"
DEPTH = ROOT / "analysis" / "output" / "b06"
REPO = "hyjuy/FactoryOpsAi"
EVIDENCE = {
    "가상 FAB 시뮬레이션": "analysis/sim.py",
    "시뮬레이션 결과 적재": "analysis/pipeline/load_run.py",
    "설비 상태와 가동률 API": "src/FactoryOps.Api/Equipment/StateSummaryController.cs",
    "센서 입력과 SPC 알람 API": "src/FactoryOps.Api/Spc/SensorImportsController.cs",
    "공개 BOSCH 식각 분석": "analysis/experiments/r3_fdc_bosch.py",
}


def load_csv(folder, filename):
    with (folder / filename).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def only(rows, **fields):
    matched = [r for r in rows if all(r.get(k) == v for k, v in fields.items())]
    if len(matched) != 1:
        raise ValueError(f"Expected one CSV row for {fields!r}, got {len(matched)}")
    return matched[0]


def counts(row, fields):
    return {key: int(row[key]) for key in fields.split()}


def import_analysis(folder, recorded_on):
    alignment = load_csv(folder, "line_alignment_96.csv")
    ids = {(row["day"], int(row["wafer"])) for row in alignment}
    if not ids or len(ids) != len(alignment):
        raise ValueError("Alignment cohort is empty or contains duplicate wafers")
    transitions = only(load_csv(folder, "line_sustained_transition_by_day.csv"), day="all")
    gap = only(load_csv(folder, "line_gap_aware_summary.csv"), group="all", gap_limit_s="0.2")
    old = counts(gap, "original_matches original_misses original_extras")
    current = counts(transitions, "all_refs deferred_refs old_hits old_misses old_extras new_hits new_misses new_extras")
    if any(current[key] != int(gap[key2]) for key, key2 in [
        ("all_refs", "all_refs"), ("deferred_refs", "deferred_refs"),
        ("old_hits", "scored_matches"), ("old_misses", "remaining_misses"), ("old_extras", "remaining_extras")]):
        raise ValueError("Gap study and sustained-change study refer to different results")
    if any(current[f"{mode}_hits"] + current[f"{mode}_misses"] + current["deferred_refs"] != current["all_refs"]
           for mode in ("old", "new")) or old["original_matches"] + old["original_misses"] != current["all_refs"]:
        raise ValueError("Transition totals do not balance")
    depth_csv = load_csv(DEPTH, "depth_summary.csv")
    comparisons = load_csv(DEPTH, "depth_comparisons.csv")
    depth = {}
    for key in ("lot_holdout", "chronological"):
        position, sensors, oes = (only(depth_csv, validation=key, model=m) for m in ("position", "sensors", "sensors_oes"))
        if len({(r["wafers"], r["test_lots"]) for r in (position, sensors, oes)}) != 1:
            raise ValueError("Depth evaluations must use the same cohort")
        change = only(comparisons, validation=key, model="sensors_oes", reference="sensors")
        depth[key] = counts(sensors, "wafers test_lots") | {
            "position": float(position["mae_um"]), "sensors": float(sensors["mae_um"]), "oes": float(oes["mae_um"]),
            "oes_ci95": [float(change["ci95_low"]), float(change["ci95_high"])]}
    return {
        "date": recorded_on, "wafers": len(ids),
        "days": len({day for day, _ in ids}),
        "band_pass": sum(row.get("band_status") == "pass" for row in alignment),
        "line_pass": sum(row["status"] == "pass" for row in alignment),
        "transitions": current | old,
        "depth": depth,
    }


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, encoding="utf-8").strip()


def refresh_git():
    evidence = []
    for label, path in EVIDENCE.items():
        sha = command("git", "log", "-1", "--format=%H", "--", path)
        if not sha:
            raise ValueError(f"No tracked revision for {path}")
        evidence.append({"label": label, "path": path, "sha": sha})
    keys = "number,title,state,isDraft,url"
    tracked = [39, 40, 41]
    recent = json.loads(command("gh", "pr", "list", "--repo", REPO, "--state", "all",
                                "--limit", "5", "--json", keys))
    relevant = []
    for number in tracked:
        known = next((r for r in recent if r["number"] == number), None)
        relevant.append(known or json.loads(command("gh", "pr", "view", str(number), "--repo", REPO, "--json", keys)))
    return {"evidence": evidence, "tracked": relevant, "recent": recent}


def bar(label, number, total, text, better=False):
    width = min(100, 100 * number / total) if total else 0
    style = ' class="oes-better"' if better else ""
    return (f'<div><div class="oes-bar-label"><span>{label}</span><b>{text}</b></div>'
            f'<div class="oes-bar-track" aria-hidden="true"><span{style} style="width:{width:.2f}%"></span></div></div>')


def bars(title, label, before, after, caption):
    return f'<figure class="card" aria-label="{label}"><h3>{title}</h3><div class="oes-bars">{before}{after}</div><figcaption>{caption}</figcaption></figure>'


def metrics(data):
    n = data["wafers"]
    old, new = data["band_pass"], data["line_pass"]
    html = [bars("정렬 통과 웨이퍼", "정렬 통과 웨이퍼 수",
                 bar("450–650 nm 평균", old, n, f"{old} / {n}장"),
                 bar("F·C₂ 발광선", new, n, f"{new} / {n}장", True),
                 f"같은 {n}장을 대상으로 후반 전환이 ±0.6초 안에 일치하는지 확인했다.")]
    for key, title in (("lot_holdout", "식각 깊이 평균절대오차"), ("chronological", "이후 로트의 깊이 오차")):
        d = data["depth"][key]
        scale = max(.05, (int(max(d["position"], d["sensors"], d["oes"]) / .05) + 1) * .05)
        low, high = d["oes_ci95"]
        caption = (f"로트를 하나씩 빼고 {d['test_lots']}개 로트 {d['wafers']}장을 평가했다."
                   if key == "lot_holdout" else f"과거 로트로 학습하고 이후 {d['test_lots']}개 로트의 {d['wafers']}장을 평가했다.")
        html.append(bars(title, title, bar("로트 안 순번만", d["position"], scale, f"{d['position']:.3f} µm"),
                         bar("순번·공정 센서·공정 시간", d["sensors"], scale, f"{d['sensors']:.3f} µm", True)
                         + bar("여기에 F/C₂ 로그비 추가", d["oes"], scale, f"{d['oes']:.3f} µm"),
                         f"{caption} OES를 추가한 오차 변화의 95% 신뢰구간은 {low:+.3f}~{high:+.3f} µm다. 막대 축은 0–{scale:.2f} µm다."))
    return '\n'.join(html)


def transition_rows(data):
    t = data["transitions"]
    rows = [
        ("모든 전환 평가", t["original_matches"], t["original_misses"], t["original_extras"], 0),
        ("0.20초 초과 기록 공백 보류 + 기울기 검출", t["old_hits"], t["old_misses"], t["old_extras"], t["deferred_refs"]),
        ("같은 공백 보류 + 발광비 지속 조건", t["new_hits"], t["new_misses"], t["new_extras"], t["deferred_refs"]),
    ]
    return '\n'.join(f'<tr><th scope="row">{label}</th><td>{matches:,}</td><td>{misses:,}</td><td>{extras:,}</td><td>{held:,}</td></tr>'
                     for label, matches, misses, extras, held in rows)



def transition_note(data):
    t = data["transitions"]
    removed_extra = t["old_extras"] - t["new_extras"]
    added_miss = t["new_misses"] - t["old_misses"]
    return ('<h3>후반 전환 검출 비교</h3>'
            f'<p>기록 공백 보류 적용 후 기울기 검출은 누락 {t["old_misses"]:,}건·추가 검출 {t["old_extras"]:,}건, '
            f'지속 조건은 누락 {t["new_misses"]:,}건·추가 검출 {t["new_extras"]:,}건이었다. '
            f'추가 검출 감소량 {removed_extra:+,}건, 누락 변화량 {added_miss:+,}건을 함께 봐야 한다. '
            '현재 검토안은 기울기 방식의 의심 후보를 별도 표시하는 것이다.</p>')


def git_cards(snapshot):
    state = {"OPEN": "열림", "CLOSED": "닫힘", "MERGED": "병합"}
    prefix = f"https://github.com/{REPO}"
    evidence = []
    for item in snapshot["evidence"]:
        path, sha = item["path"], item["sha"]
        if not (path in EVIDENCE.values() and (ROOT / path).is_file() and re.fullmatch(r"[a-f0-9]{40}", sha)):
            raise ValueError(f"Invalid architecture evidence: {path}")
        evidence.append(f'<li>{escape(item["label"])} · <a href="../{escape(path, quote=True)}">코드</a> · '
                        f'<a href="{prefix}/commit/{sha}">{sha[:7]}</a></li>')
    pr = []
    seen = set()
    for item in snapshot["tracked"] + snapshot["recent"]:
        n = int(item["number"])
        if n in seen:
            continue
        seen.add(n)
        display = "초안" if item["isDraft"] else state[item["state"]]
        pr.append(f'<li><a href="{prefix}/pull/{n}">#{n}</a> {escape(item["title"])} · <strong>{display}</strong></li>')
    return (
        '<div class="card"><h3>GitHub PR 상태</h3><ul>' + '\n'.join(pr) + '</ul>'
        '<p>최근 PR과 계획 관련 PR을 추적한다. 병합 상태만으로 다른 기능의 완료를 판정하지 않는다.</p></div>',
        '<div class="card"><h3>시스템 구성의 구현 근거</h3><ul>' + '\n'.join(evidence) +
        '</ul><p>표시한 커밋은 해당 코드 경로의 마지막 변경이다. 실측 OES 시험 적재와 통합 화면은 별도 검증 항목이다.</p></div>',
    )


def replace_block(page, key, body):
    expression = re.compile(rf"(<!-- overview:{key} -->).*?(<!-- /overview:{key} -->)", re.S)
    updated, changed = expression.subn(lambda m: m[1] + "\n" + body + "\n" + m[2], page)
    if changed != 1:
        raise ValueError(f"Expected one HTML block for {key}, got {changed}")
    return updated


def render(page, analysis, snapshot):
    pr, evidence = git_cards(snapshot)
    n, days, depth = analysis["wafers"], analysis["days"], analysis["depth"]["lot_holdout"]
    for key, body in {
        "metrics": metrics(analysis),
        "transitions": transition_rows(analysis),
        "snapshot-date": f'<p class="lead">최신 분석 요약 · <time datetime="{escape(analysis["date"], quote=True)}">{escape(analysis["date"])}</time></p>',
        "transition-note": transition_note(analysis),
        "git-prs": pr,
        "git-evidence": evidence,
        "oes-summary": (f'<h3>{analysis["date"]} 분석 · 공정 기록과 OES {n}장 연결</h3>'
                        f'<p>완성된 {days}일분을 검수했다. 식각 깊이가 있는 {depth["wafers"]}장으로 로트 단위 검증을 했다. '
                        '<a href="#oes-work">분석 흐름과 비교 결과</a></p>'),
    }.items():
        page = replace_block(page, key, body)
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="fail when the committed page differs from its inputs")
    mode.add_argument("--import-analysis", type=Path, help="import a completed local B02 output folder")
    mode.add_argument("--refresh-git", action="store_true", help="snapshot PRs and Git evidence")
    parser.add_argument("--date", type=date.fromisoformat, help="analysis date (ISO); defaults to the date in Seoul")
    args = parser.parse_args()
    if args.date and not args.import_analysis:
        parser.error("--date requires --import-analysis")
    source = DATA / "oes.json"
    snapshot = DATA / "git.json"
    if args.import_analysis:
        day = args.date or datetime.now(timezone(timedelta(hours=9))).date()
        analysis = import_analysis(args.import_analysis, day.isoformat())
    else:
        analysis = json.loads(source.read_text(encoding="utf-8"))
    git = refresh_git() if args.refresh_git else json.loads(snapshot.read_text(encoding="utf-8"))
    original = PAGE.read_text(encoding="utf-8")
    generated = render(original, analysis, git)
    if args.check:
        if generated != original:
            parser.exit(1, "plan-overview.html is stale. Run python scripts/update_overview.py.\n")
        return
    for path, value in ((source, analysis), (snapshot, git)):
        text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
    if generated != original:
        PAGE.write_text(generated, encoding="utf-8", newline="")
    print("Overview synchronized.")


if __name__ == "__main__":
    main()
