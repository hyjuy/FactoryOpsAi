"""B07: 화면(monitor.html)이 세는 지표가 daily_report와 같다. 화면의 계산 부분을 꺼내 Node로 실행한다."""
import csv
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from experiments.a07_replay import _camel, daily_report, scenario
from params import load_params

ROOT = Path(__file__).resolve().parents[2]
RUNNER = """
const { events, pageSize, broken } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const get = async url => {
  const query = new URL(url, "http://x").searchParams, start = (query.get("page") - 1) * query.get("pageSize");
  const shift = broken && start > 0 ? 1 : 0;   // 읽는 사이에 앞쪽에 한 건이 끼어든 것처럼 민다
  return { items: events.slice(start - shift, start - shift + +query.get("pageSize")), totalCount: events.length + shift };
};
readAll(get, "/api/lot-events", { runId: "r" }, pageSize).then(rows => console.log(JSON.stringify(summarize(rows))), error => { console.error(error.message); process.exit(3); });
"""


def screen(events: list[dict], page_size: int, broken: bool = False) -> subprocess.CompletedProcess:
    node = shutil.which("node")
    if node is None and "CI" not in os.environ:
        pytest.skip("Node가 없어 화면 계산을 실행하지 못했다")
    html = (ROOT / "src/FactoryOps.Api/wwwroot/monitor.html").read_text(encoding="utf-8")
    code = html.split("// 계산 시작", 1)[1].split("\n", 1)[1].split("// 계산 끝", 1)[0]
    rows = [{_camel(k): v or None for k, v in e.items()} | {"occurredAt": e["occurred_at"].replace("Z", "+00:00")} for e in events]
    return subprocess.run([node, "-e", code + RUNNER], input=json.dumps({"events": rows, "pageSize": page_size, "broken": broken}),
                          capture_output=True, text=True, encoding="utf-8")


def read_csv(name: str) -> list[dict]:
    with open(ROOT / "analysis/output/a07" / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def events():
    return scenario(load_params())[0]


@pytest.mark.parametrize("page_size", [5000, 1000, 9612, 97])
def test_screen_totals_equal_the_daily_report(events, page_size):
    assert len(events) == 9612
    out = json.loads(screen(events, page_size).stdout)
    report = read_csv("daily_report.csv")
    total = lambda name: sum(float(r[name]) for r in report)  # noqa: E731
    assert [out[k] for k in ("released", "completed", "scrapped")] == [total(k) for k in ("released", "completed", "scrapped")]
    assert out["left"] == int(report[-1]["wip_end"]) and out["openDowns"] == 0
    # 화면은 소수 둘째 자리까지 보인다. 보고서는 날마다 넷째 자리로 반올림해서 합이 조금 다를 수 있다
    for name in ("failure", "pm"):
        assert round(out[f"{name}Ms"] / 3.6e6, 2) == round(total(f"{name}_down_h"), 2)
        assert out[f"{name}Ms"] / 3.6e6 == pytest.approx(total(f"{name}_down_h"), abs=len(report) * 5e-5)
    rows = read_csv("downtime_by_equipment.csv")
    assert [(r["code"], r["failureCount"], r["pmCount"]) for r in out["equipment"]] == [
        (r["equipment_code"], int(r["failure_count"]), int(r["pm_count"])) for r in rows]


def test_open_downtime_is_left_out_like_the_daily_report(events):
    cut = next(i for i, e in enumerate(events) if e["event_type"] == "EquipmentDown") + 1
    out = json.loads(screen(events[:cut], 5000).stdout)
    [day] = daily_report(events[:cut], [])
    assert out["openDowns"] == 1 and out["failureMs"] + out["pmMs"] == 0 == day["failure_down_h"] + day["pm_down_h"]
    assert out["left"] == day["wip_end"]


def test_rows_shifted_while_reading_are_reported(events):
    result = screen(events, 1000, broken=True)
    assert result.returncode == 3 and "바뀌었습니다" in result.stderr
