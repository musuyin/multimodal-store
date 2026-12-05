#!/usr/bin/env python3
"""Keep the existing MMAUD systemd download resumable across temporary outages."""
from __future__ import annotations

import argparse
import json
import runpy
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UNIT = "rag-download-mmaud.service"
POLL_SECONDS = 15
STALL_SECONDS = 600
MAX_RETRY_SECONDS = 900
MEANINGFUL_IO = 1024**2
RESET_AFTER_WRITE = 16 * MEANINGFUL_IO
TRANSIENT_HTTP = {408, 500, 502, 503, 504}
NETWORK_ERRORS = {"ChunkedEncodingError", "ConnectTimeout", "ConnectionError",
                  "ProxyError", "ReadTimeout", "SSLError", "Timeout"}
MMAUD_URL = "https://huggingface.co/api/datasets/Yuan-Shenghai/MMAUD"


def log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}), flush=True)


def command(*args: str, timeout: int = 20) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True, encoding="utf-8",
                          timeout=timeout).stdout


def service_status() -> dict[str, str]:
    output = command("systemctl", "--user", "show", UNIT,
                     "-p", "ActiveState", "-p", "SubState", "-p", "MainPID",
                     "-p", "InvocationID", "-p", "ExecMainCode")
    return dict(line.split("=", 1) for line in output.splitlines())


def process_io(pid: int) -> tuple[int, int] | None:
    try:
        lines = Path(f"/proc/{pid}/io").read_text().splitlines()
    except FileNotFoundError:
        return None
    counters = dict(line.split(": ", 1) for line in lines)
    return int(counters["rchar"]), int(counters["wchar"])


def invocation_events(invocation: str) -> list[dict[str, Any]]:
    if not invocation or invocation == "0" * 32:
        return []
    lines = command("journalctl", "--user", f"_SYSTEMD_INVOCATION_ID={invocation}",
                    "--no-pager", "-o", "cat", "-n", "100").splitlines()
    return [json.loads(line) for line in lines if line.startswith("{\"event\":")]


def recoverable_failure(status: dict[str, str], paused: dict[str, Any]) -> bool:
    if paused:
        http_status = paused.get("http_status")
        if http_status is not None:
            return http_status in TRANSIENT_HTTP
        return paused.get("reason") in NETWORK_ERRORS
    return status.get("ExecMainCode") in {"2", "3"}  # killed or dumped core


@dataclass
class Progress:
    pid: int = 0
    total_io: int = 0
    written: int = 0
    last_progress: float = 0

    def observe(self, pid: int, counters: tuple[int, int], now: float) -> tuple[bool, bool]:
        read, written = counters
        if self.pid != pid:
            self.pid, self.total_io, self.written = pid, read + written, written
            self.last_progress = now
            return False, False
        if read + written - self.total_io >= MEANINGFUL_IO:
            self.total_io = read + written
            self.last_progress = now
        advanced = written - self.written >= RESET_AFTER_WRITE
        if advanced:
            self.written = written
        return now - self.last_progress >= STALL_SECONDS, advanced


@dataclass
class Backoff:
    delay: int = POLL_SECONDS
    due: float | None = None

    def ready(self, now: float) -> bool:
        if self.due is None:
            self.due = now + self.delay
            log("watch_retry_wait", seconds=self.delay)
            return False
        return now >= self.due

    def tried(self, now: float) -> None:
        self.delay = min(self.delay * 2, MAX_RETRY_SECONDS)
        self.due = now + self.delay
        log("watch_retry_wait", seconds=self.delay)


def check_proxy(client: dict[str, Any], proxy_file: Path, job: Path, name: str | None) -> str:
    url, size = MMAUD_URL, None
    if name:
        plan = json.loads((job / "download-plan.json").read_text(encoding="utf-8"))
        target = next(item for item in plan["targets"] if item["path"] == name)
        url, size = target["url"], target["expected_size"]
    partial = job / "partial" / client["relative_path"](name) if name else None
    needs_range = partial is not None and partial.exists() and partial.stat().st_size > 0
    client["validate_url"](url)
    proxy = proxy_file.read_text(encoding="utf-8").strip()
    requests = client["requests"]
    try:
        with client["PublicSession"]() as session, session.get(
            url, proxies={"https": proxy}, headers={"Range": "bytes=0-0"} if size else {},
            stream=True, timeout=(8, 12),
        ) as response:
            status = response.status_code
            valid_range = status == 206 and response.headers.get("Content-Range") == f"bytes 0-0/{size}"
            log("watch_proxy_probe", http_status=status, path=name)
            if valid_range or (status == 200 and not needs_range):
                return "ready"
            return "retry" if status in TRANSIENT_HTTP else "blocked"
    except requests.exceptions.SSLError as error:
        certificate_failure = "CERTIFICATE_VERIFY_FAILED" in str(error).upper()
        log("watch_proxy_probe", reason="certificate verification failed" if certificate_failure else "TLS error")
        return "blocked" if certificate_failure else "retry"
    except requests.RequestException as error:
        log("watch_proxy_probe", reason=type(error).__name__)
        return "retry" if type(error).__name__ in NETWORK_ERRORS else "blocked"


def watch(client: dict[str, Any], proxy_file: Path, job: Path) -> None:
    progress, backoff = Progress(), Backoff()
    pending = blocked = None
    target = None
    log("watch_started", poll_seconds=POLL_SECONDS, stall_seconds=STALL_SECONDS)
    while True:
        try:
            status = service_status()
            state = status["ActiveState"]
            pid = int(status["MainPID"])
            invocation = status["InvocationID"]
            now = time.monotonic()
            stalled = False
            if state == "active" and status["SubState"] == "running" and pid:
                counters = process_io(pid)
                if counters is not None:
                    stalled, advanced = progress.observe(pid, counters, now)
                    if advanced:
                        backoff = Backoff()
            if state != "failed" and not stalled:
                pending, backoff.due = None, None
            elif invocation != blocked:
                key = (invocation, state)
                if pending != key:
                    events = invocation_events(invocation)
                    pending, backoff.due = key, None
                    paused = next((event for event in reversed(events) if event["event"] == "paused"), {})
                    if state == "failed" and not recoverable_failure(status, paused):
                        blocked = invocation
                        log("watch_paused", reason=paused.get("reason", "unclassified failure"),
                            http_status=paused.get("http_status"))
                    else:
                        transfer = next((event for event in reversed(events) if event["event"] == "transfer"), {})
                        target = paused.get("path") if state == "failed" else transfer.get("path")
                        log("watch_recovery_pending", state=state, path=target)
                if blocked != invocation and backoff.ready(now):
                    result = check_proxy(client, proxy_file, job, target)
                    if result == "blocked":
                        blocked = invocation
                        log("watch_paused", reason="download endpoint rejected the recovery check", path=target)
                    else:
                        backoff.tried(time.monotonic())
                        if result == "ready" and service_status() == status:
                            latest = process_io(pid) if stalled else None
                            if not stalled or (latest is not None and progress.observe(
                                pid, latest, time.monotonic(),
                            )[0]):
                                command("systemctl", "--user", "restart", UNIT, timeout=110)
                                log("watch_restarted", previous_state=state, path=target)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, StopIteration) as error:
            log("watch_check_error", reason=type(error).__name__)
        time.sleep(POLL_SECONDS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--proxy-config", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    watch(runpy.run_path(str(args.worker)), args.proxy_config, args.job)


if __name__ == "__main__":
    main()
