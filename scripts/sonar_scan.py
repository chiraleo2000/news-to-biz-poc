"""Helper script to run SonarQube scan in Docker and summarize issues/hotspots."""
from __future__ import annotations

import base64
import contextlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode, urlparse

BASE_URL = os.environ.get("SONAR_URL", "http://127.0.0.1:19000")
USER = os.environ.get("SONAR_USER", "admin")
PASS = os.environ.get("SONAR_PASS", "admin")
PROJECT = os.environ.get("SONAR_PROJECT", "news-to-biz-poc")


def _api(method: str, path: str, data: dict | None = None, params: dict | None = None) -> dict:
    parsed = urlparse(BASE_URL)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported SONAR_URL: {BASE_URL}")
    req_path = path + (("?" + urlencode(params)) if params else "")
    auth = base64.b64encode(f"{USER}:{PASS}".encode()).decode()
    body = urlencode(data) if data else None
    headers = {"Authorization": f"Basic {auth}"}
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(parsed.netloc, timeout=20)
    try:
        conn.request(method, req_path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status} on {path}: {raw}")
        return json.loads(raw) if raw else {}
    finally:
        conn.close()


def _wait_for_ce_task(task_id: str | None) -> None:
    for _ in range(45):
        if task_id:
            task_info = _api("GET", "/api/ce/task", params={"id": task_id}).get("task", {})
        else:
            tasks = _api(
                "GET",
                "/api/ce/activity",
                params={"component": PROJECT, "status": "PENDING,IN_PROGRESS,SUCCESS,FAILED,CANCELED"},
            ).get("tasks", [])
            task_info = tasks[0] if tasks else {}
        if task_info.get("status") in ("SUCCESS", "FAILED", "CANCELED"):
            print("CE_STATUS:", task_info.get("status"))
            return
        time.sleep(2)


def _run_scanner(root: Path, docker_bin: str, token: str) -> int:
    cmd = [
        docker_bin,
        "compose",
        "--profile",
        "sonar",
        "run",
        "--rm",
        "-e",
        f"SONAR_TOKEN={token}",
        "sonar-scanner",
    ]
    proc = subprocess.run(cmd, check=False, cwd=root, capture_output=True, text=True)  # noqa: S603
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    if proc.returncode != 0:
        return proc.returncode
    m = re.search(r"ce/task\?id=([A-Za-z0-9_-]+)", proc.stdout)
    _wait_for_ce_task(m.group(1) if m else None)
    return 0


def _print_results() -> None:
    issues = _api(
        "GET",
        "/api/issues/search",
        params={"componentKeys": PROJECT, "resolved": "false", "ps": 200},
    )
    hotspots = _api("GET", "/api/hotspots/search", params={"project": PROJECT, "ps": 200})
    qg = _api("GET", "/api/qualitygates/project_status", params={"projectKey": PROJECT})

    print("QUALITY_GATE:", qg.get("projectStatus", {}).get("status"))
    print("ISSUES_TOTAL:", issues.get("total", 0))
    for i in issues.get("issues", []):
        print(
            f"[ISSUE] {i.get('severity')} | {i.get('type')} | {i.get('rule')} | "
            f"{i.get('component')}:{i.get('line')} | {i.get('message')}"
        )
    print("HOTSPOTS_TOTAL:", hotspots.get("paging", {}).get("total", 0))
    for hs in hotspots.get("hotspots", []):
        print(
            f"[HOTSPOT] {hs.get('vulnerabilityProbability')} | {hs.get('status')} | "
            f"{hs.get('securityCategory')} | {hs.get('component')}:{hs.get('line')} | {hs.get('message')}"
        )


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    docker_bin = shutil.which("docker")
    if not docker_bin:
        print("docker CLI not found in PATH", file=sys.stderr)
        return 1

    with contextlib.suppress(RuntimeError):
        _api("POST", "/api/projects/create", data={"name": "News-to-Biz PoC", "project": PROJECT})
    with contextlib.suppress(RuntimeError):
        _api("POST", "/api/user_tokens/revoke", data={"name": "n2b-scan"})
    token = _api("POST", "/api/user_tokens/generate", data={"name": "n2b-scan"})["token"]

    if "--fetch-only" not in sys.argv:
        rc = _run_scanner(root, docker_bin, token)
        if rc != 0:
            return rc

    _print_results()
    return 0


if __name__ == "__main__":
    sys.exit(main())
