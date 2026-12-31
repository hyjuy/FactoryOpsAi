"""FactoryOps API 클라이언트 (표준 라이브러리 urllib만 사용).

- `/api/auth/login`으로 로그인하고 bearer 토큰을 붙인다.
- 토큰이 만료되어 401이 오면 한 번 다시 로그인하고 같은 요청을 다시 보낸다.
- 비밀번호와 토큰은 출력하거나 예외 메시지에 넣지 않는다.

테스트에서는 `transport`에 가짜 함수를 넣어 네트워크 없이 확인한다.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

# transport(method, url, headers, body_bytes) -> (status, response_bytes)
Transport = Callable[[str, str, dict, bytes | None], tuple[int, bytes]]

ENV_API = "FACTORYOPS_API"
ENV_USER = "FACTORYOPS_ADMIN_USERNAME"
ENV_PASSWORD = "FACTORYOPS_ADMIN_PASSWORD"
# Windows에서 localhost는 IPv6를 먼저 시도해 요청마다 약 2초 늦어진다 (compose는 127.0.0.1에만 연다)
DEFAULT_API = "http://127.0.0.1:5080"


class ApiError(Exception):
    def __init__(self, status: int, method: str, path: str, detail: str):
        super().__init__(f"{method} {path} → {status}: {detail}")
        self.status = status
        self.detail = detail


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float = 120.0):
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@dataclass
class Credentials:
    api: str
    username: str
    password: str

    @classmethod
    def from_env(cls) -> "Credentials":
        user, pw = os.environ.get(ENV_USER), os.environ.get(ENV_PASSWORD)
        if not user or not pw:
            raise SystemExit(f"환경 변수 {ENV_USER}, {ENV_PASSWORD}를 설정하세요 (값은 출력하지 않습니다).")
        return cls(os.environ.get(ENV_API, DEFAULT_API).rstrip("/"), user, pw)

    def __repr__(self) -> str:  # 비밀번호가 로그에 찍히지 않게
        return f"Credentials(api={self.api!r}, username={self.username!r}, password=***)"


class FactoryOpsClient:
    def __init__(self, creds: Credentials, transport: Transport | None = None):
        self.creds = creds
        self.transport = transport or urllib_transport
        self._token: str | None = None
        self.logins = 0

    # ---- 인증 ----
    def login(self) -> None:
        body = json.dumps({"userName": self.creds.username, "password": self.creds.password}).encode()
        status, data = self.transport("POST", self.creds.api + "/api/auth/login",
                                      {"Content-Type": "application/json; charset=utf-8"}, body)
        if status != 200:
            raise ApiError(status, "POST", "/api/auth/login", "로그인 실패 (계정·비밀번호 확인)")
        self._token = json.loads(data)["accessToken"]
        self.logins += 1

    # ---- 요청 ----
    def request(self, method: str, path: str, *, params: dict | None = None, json_body: Any = None) -> Any:
        if self._token is None:
            self.login()
        url = self.creds.api + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        body = None if json_body is None else json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
            if body is not None:
                headers["Content-Type"] = "application/json; charset=utf-8"
            status, data = self.transport(method, url, headers, body)
            if status == 401 and attempt == 1:
                self.login()   # 토큰 만료(30분): 다시 로그인하고 한 번 더
                continue
            break
        if status >= 400:
            raise ApiError(status, method, path, _problem_detail(data))
        return json.loads(data) if data else None

    def get(self, path: str, **params) -> Any:
        return self.request("GET", path, params=params or None)

    def post(self, path: str, body: Any) -> Any:
        return self.request("POST", path, json_body=body)


def _problem_detail(data: bytes) -> str:
    """ProblemDetails(title, detail, errors)에서 사람이 읽을 부분만 꺼낸다."""
    try:
        p = json.loads(data)
    except (ValueError, TypeError):
        return (data or b"").decode("utf-8", "replace")[:500]
    if not isinstance(p, dict):
        return str(p)[:500]
    parts = [str(p[k]) for k in ("title", "detail") if p.get(k)]
    if p.get("errors"):
        parts.append(json.dumps(p["errors"], ensure_ascii=False)[:500])
    return " | ".join(parts) or str(p)[:500]
