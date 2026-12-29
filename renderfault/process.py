"""Run a trusted local executable with bounded I/O, time and environment.

Not a security sandbox. POSIX process-group handling cannot contain a process
that deliberately leaves its group. Windows fallback only kills the direct
process; hostile media requires external OS isolation.
"""
from __future__ import annotations

import os
import selectors
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .safeio import LIMIT_BYTES
from ._limit_exec import LIMIT_SETUP_EXIT


class ProbeError(RuntimeError):
    """A typed operational outcome; the display text may evolve independently."""

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        super().__init__(code if message is None else message)


def minimal_environment() -> dict[str, str]:
    if os.name == "nt":
        # Required by Windows loader; do not inherit application credentials.
        allowed = {"SYSTEMROOT", "WINDIR", "COMSPEC"}
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    else:
        env = {"LC_ALL": "C"}
    env["PATH"] = os.defpath
    return env


def kill_owned_group(process: subprocess.Popen) -> None:
    """Only target the newly created, owned process group / direct child."""
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass


def _posix_read(process: subprocess.Popen, deadline: float) -> bytes:
    stdout = bytearray()
    lengths = {0: 0, 1: 0}
    assert process.stdout is not None and process.stderr is not None
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, 0)
        selector.register(process.stderr, selectors.EVENT_READ, 1)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProbeError("PROBE_TIMEOUT")
            ready = selector.select(remaining)
            if not ready:
                raise ProbeError("PROBE_TIMEOUT")
            for key, _ in ready:
                chunk = os.read(key.fd, 16384)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                lengths[key.data] += len(chunk)
                if lengths[key.data] > LIMIT_BYTES:
                    raise ProbeError("PROBE_OUTPUT_LIMIT")
                if key.data == 0:
                    stdout.extend(chunk)
    return bytes(stdout)


def _windows_read(process: subprocess.Popen, deadline: float) -> bytes:
    """Concurrently drain bounded direct-child output, with one wait deadline."""
    stdout = bytearray()
    exceeded = threading.Event()
    broken = threading.Event()

    def drain(pipe, save: bool) -> None:
        count = 0
        try:
            while chunk := pipe.read(16384):
                count += len(chunk)
                if count > LIMIT_BYTES:
                    exceeded.set()
                    return
                if save:
                    stdout.extend(chunk)
        except (OSError, ValueError):
            broken.set()
        finally:
            pipe.close()

    threads = [threading.Thread(target=drain, args=(process.stdout, True), daemon=True),
               threading.Thread(target=drain, args=(process.stderr, False), daemon=True)]
    for thread in threads:
        thread.start()
    while any(thread.is_alive() for thread in threads):
        if exceeded.is_set():
            raise ProbeError("PROBE_OUTPUT_LIMIT")
        if broken.is_set():
            raise ProbeError("PROBE_PIPE_ERROR")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProbeError("PROBE_TIMEOUT")
        for thread in threads:
            thread.join(min(remaining, 0.01))
    if exceeded.is_set():
        raise ProbeError("PROBE_OUTPUT_LIMIT")
    if broken.is_set():
        raise ProbeError("PROBE_PIPE_ERROR")
    return bytes(stdout)


def linux_limited_argv(argv: list[str]) -> list[str]:
    """Add an isolated Python launcher on Linux; otherwise preserve argv."""
    if not sys.platform.startswith("linux"):
        return argv
    if not argv or not Path(argv[0]).is_absolute():
        raise ProbeError("PROBE_LIMIT_SETUP")
    launcher = Path(__file__).resolve().with_name("_limit_exec.py")
    return [str(Path(sys.executable).resolve()), "-I", "-S", str(launcher), *argv]


def bounded_process(argv: list[str], timeout: float = 20, cwd: Path | None = None,
                    *, linux_limits: bool = False) -> bytes:
    if timeout <= 0:
        raise ValueError("Timeout must be positive")
    restricted = linux_limits and sys.platform.startswith("linux")
    if restricted:
        argv = linux_limited_argv(argv)
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, shell=False, close_fds=True,
                                   env=minimal_environment(), cwd=cwd,
                                   start_new_session=os.name == "posix")
    except OSError:
        raise ProbeError("PROBE_UNAVAILABLE") from None
    try:
        data = (_posix_read(process, deadline) if os.name == "posix"
                else _windows_read(process, deadline))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProbeError("PROBE_TIMEOUT")
        try:
            code = process.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            raise ProbeError("PROBE_TIMEOUT") from None
    except BaseException:
        # Kill the group even when its leader exited but descendants own pipes.
        kill_owned_group(process)
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        raise
    finally:
        # POSIX reader doesn't use threads. On Windows, avoid blocking on an
        # inherited pipe held open by a descendant after timeout.
        if os.name == "posix":
            for pipe in (process.stdout, process.stderr):
                if pipe is not None:
                    pipe.close()
    if restricted and code == LIMIT_SETUP_EXIT:
        raise ProbeError("PROBE_LIMIT_SETUP")
    if code < 0:
        raise ProbeError("PROBE_TERMINATED")
    if code:
        raise ProbeError("PROBE_FAILED")
    return data
