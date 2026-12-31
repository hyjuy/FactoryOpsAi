"""B08: A08 비교 실행기를 쓰는 로컬 전용 화면 서버. 설명은 docs/scenarios/B08_COMPARE_SCREEN.md.

실행 (저장소 루트에서): python analysis/compare_server.py [--port 8600]
결과: analysis/output/raw/compare/<실행 ID>/ (커밋하지 않음). run.json이 있는 폴더만 끝난 실행이다.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from experiments import a08_compare as a08
from experiments import a08_compare_example as ex
from params import load_params

ANALYSIS = Path(__file__).resolve().parent
ROOT = ANALYSIS / "output" / "raw" / "compare"
FILES = ("summary.csv", "daily_results.csv", "period_results.csv", "baseline_config.json", "change_request.json",
         "run.json")
SERIES = ("completed", "wip_end", "wip_Clean", "wip_Deposition", "wip_Photo", "wip_Etch", "wip_Metrology")
MAX_BODY = 10_000
MAX_REASON = 500


def problem(status: int, code: str, detail: str, title: str = "Request rejected") -> dict:
    return {"title": title, "status": status, "detail": detail, "key": None, "code": code}


def check(body) -> dict:
    """실행 전에 모든 입력을 검사한다. 잘못되면 CompareError."""
    if not isinstance(body, dict) or not isinstance(body.get("key"), str):
        raise a08.CompareError("wrong_type", "key", "key, old, new, load, reason이 있는 JSON 객체여야 한다")
    request = {k: body.get(k) for k in ("key", "old", "new", "load", "reason")}
    a08.validate(load_params(), [{k: request[k] for k in ("key", "old", "new")}])
    a08.validate_load(request["load"])
    if not isinstance(request["reason"], str):
        raise a08.CompareError("wrong_type", "reason", "글이어야 한다")
    request["reason"] = request["reason"].strip()
    if not 1 <= len(request["reason"]) <= MAX_REASON:
        raise a08.CompareError("out_of_range", "reason", f"1~{MAX_REASON}자: {len(request['reason'])}자")
    return request


def result(folder: Path) -> dict:
    """저장된 파일만 읽어 화면용 값을 만든다. 일별 값은 시드 평균."""
    change = json.loads((folder / "change_request.json").read_text(encoding="utf-8"))
    with open(folder / "summary.csv", encoding="utf-8", newline="") as f:
        summary = [{k: v if k == "metric" else None if math.isnan(float(v)) else float(v) for k, v in row.items()}
                   for row in csv.DictReader(f)]
    roles = {change["baseline_run_id"]: "baseline", change["run_id"]: "candidate"}
    daily = {role: {k: [0.0] * change["run_days"] for k in SERIES} for role in roles.values()}
    with open(folder / "daily_results.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            for k in SERIES:
                daily[roles[row["run_id"]]][k][int(row["day"]) - 1] += float(row[k]) / len(change["seeds"])
    return {"run": json.loads((folder / "run.json").read_text(encoding="utf-8")), "change": change,
            "summary": summary, "daily": daily}


class CompareServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows에서는 재사용을 켜면 서버 두 개가 같은 포트를 열어 동시 실행 제한이 깨진다.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int, root: Path = ROOT, **run_args):
        super().__init__(("127.0.0.1", port), Handler)
        self.root, self.run_args = root, run_args
        self.lock, self.job = threading.Lock(), {"status": "idle"}

    def runs(self) -> list[str]:
        return sorted(p.parent.name for p in self.root.glob("*/run.json"))

    def start(self, request: dict) -> bool:
        with self.lock:
            if self.job["status"] == "running":
                return False
            self.job = {"status": "running", "request": request, "started": time.time()}
        threading.Thread(target=self._run, args=(request,), daemon=True).start()
        return True

    def _run(self, request: dict) -> None:
        now, begin = datetime.now(), time.perf_counter()
        run, end = now.strftime("%Y%m%d-%H%M%S-%f"), {"request": request}
        folder = self.root / run
        try:
            a08.compare([{k: request[k] for k in ("key", "old", "new")}], folder, request["load"], **self.run_args)
            info = request | {"id": run, "started_at": now.isoformat(timespec="seconds"),
                              "elapsed_s": round(time.perf_counter() - begin, 1)}
            # run.json을 마지막에 한 번에 놓아, 쓰다가 멈춘 폴더가 끝난 실행으로 보이지 않게 한다.
            (folder / "run.tmp").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
            (folder / "run.tmp").replace(folder / "run.json")
            end |= {"status": "done", "id": run}
        except a08.CompareError as e:
            end |= {"status": "failed", "problem": e.problem}
        except Exception as e:
            traceback.print_exc()
            end |= {"status": "failed", "problem": problem(500, "run_failed", f"{type(e).__name__}: {e}", "Run failed")}
        self.job = end

    def state(self) -> dict:
        params, runs, job = load_params(), self.runs(), dict(self.job)
        if "started" in job:
            job["elapsed_s"] = round(time.time() - job.pop("started"))
        batch_max = a08.current(params, "groups.Clean.batch.max_lots")
        return {"job": job, "latest": runs[-1] if runs else None, "model_version": ex.model_version(),
                "load": params["release"]["lots_per_day"],
                "settings": [{"key": k, "value": a08.current(params, k), "low": low, "high": high or batch_max}
                             for k, (_, low, high) in a08.ALLOWED.items()]}


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_request(self, *args) -> None:       # 진행 확인 요청이 1초마다 와서 기록하지 않는다
        pass

    def _send(self, status: int, body: bytes, kind: str, **headers: str) -> None:
        self.send_response(status)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff",
                     "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src "
                     "'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                     **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: dict) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _reject(self, status: int, code: str, detail: str) -> None:
        self._json(status, problem(status, code, detail))

    def _host_ok(self) -> bool:
        """다른 이름으로 들어온 요청(DNS rebinding)을 막는다."""
        if self.headers.get("Host") in {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}:
            return True
        self._reject(403, "bad_host", "이 컴퓨터에서 연 주소만 쓸 수 있다")
        return False

    def do_GET(self) -> None:
        if not self._host_ok():
            return
        parts = self.path.split("?")[0].strip("/").split("/")
        if parts == [""]:
            return self._send(200, (ANALYSIS / "compare.html").read_bytes(), "text/html; charset=utf-8")
        if parts == ["api", "state"]:
            return self._json(200, self.server.state())
        # 경로를 만들기 전에 서버가 아는 실행 ID와 파일 이름인지 본다.
        if parts[:2] == ["api", "runs"] and len(parts) in (3, 4) and parts[2] in self.server.runs():
            folder = self.server.root / parts[2]
            if len(parts) == 3:
                return self._json(200, result(folder))
            if parts[3] in FILES:
                kind = "text/csv" if parts[3].endswith(".csv") else "application/json"
                return self._send(200, (folder / parts[3]).read_bytes(), f"{kind}; charset=utf-8",
                                  Content_Disposition=f'attachment; filename="{parts[2]}-{parts[3]}"')
        self._reject(404, "not_found", "없는 주소, 실행 ID 또는 파일이다")

    def do_POST(self) -> None:
        if not self._host_ok():
            return
        if self.path != "/api/runs":
            return self._reject(404, "not_found", "없는 주소다")
        # 다른 웹 페이지는 사전 확인(CORS preflight) 없이 JSON을 보낼 수 없고, 이 서버는 그 확인에 답하지 않는다.
        if self.headers.get_content_type() != "application/json":
            return self._reject(415, "bad_content_type", "Content-Type: application/json만 받는다")
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit()):
            return self._reject(411, "length_required", "Content-Length가 필요하다")
        if len(length) > 9 or int(length) > MAX_BODY:
            return self._reject(413, "too_large", f"요청은 {MAX_BODY}바이트까지다")
        try:
            body = json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            return self._reject(400, "wrong_type", "JSON이 아니다")
        try:
            request = check(body)
        except a08.CompareError as e:
            return self._json(400, e.problem)
        if not self.server.start(request):
            return self._reject(409, "already_running", "이미 비교를 계산하고 있다. 끝난 뒤 다시 실행한다")
        self._json(202, self.server.state()["job"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8600)
    port = ap.parse_args().port
    try:
        server = CompareServer(port)
    except OSError as e:        # 이미 쓰는 포트이거나 Windows가 예약한 포트
        raise SystemExit(f"포트 {port}를 열 수 없다. 이미 켜져 있는지 보고, 아니면 --port 8700처럼 바꾼다. ({e})") from None
    print(f"http://127.0.0.1:{server.server_port} (끄기: Ctrl+C)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
