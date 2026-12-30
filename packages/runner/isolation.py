"""Process and loopback port isolation helpers for controlled local replay."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from types import TracebackType

import httpx


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return int(sock.getsockname()[1])


def wait_for_health(url: str, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_error: str | None = None
    with httpx.Client(timeout=1.0) as client:
        while time.monotonic() < deadline:
            try:
                resp = client.get(url)
                if resp.status_code == 200:
                    return
                last_error = f"HTTP {resp.status_code}"
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.05)
    raise RuntimeError(f"Service at {url} failed health check within {timeout_s}s: {last_error}")


class ManagedHttpService:
    """Starts a single isolated Python HTTP server subprocess and guarantees clean teardown."""

    def __init__(
        self,
        module_args: list[str],
        *,
        env: dict[str, str],
        health_url: str,
        cwd: str | None = None,
        timeout_s: float = 10.0,
    ) -> None:
        self._module_args = module_args
        self._env = {**os.environ, **env}
        self._health_url = health_url
        self._cwd = cwd
        self._timeout_s = timeout_s
        self._proc: subprocess.Popen[str] | None = None

    def start(self) -> None:
        self._proc = subprocess.Popen(
            [sys.executable, *self._module_args],
            env=self._env,
            cwd=self._cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            wait_for_health(self._health_url, timeout_s=self._timeout_s)
        except Exception:
            stderr = ""
            if self._proc.poll() is not None and self._proc.stderr is not None:
                stderr = self._proc.stderr.read()
            self.stop()
            raise RuntimeError(
                f"Failed starting service {self._module_args}: stderr={stderr!r}"
            ) from None

    def stop(self) -> None:
        if self._proc is None:
            return
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=5.0)
        if self._proc.stdout is not None:
            self._proc.stdout.close()
        if self._proc.stderr is not None:
            self._proc.stderr.close()
        self._proc = None

    def __enter__(self) -> ManagedHttpService:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()
