"""Run a Bash command and detach it with a local log when requested or timed out."""

from __future__ import annotations

import argparse
import math
import os
import select
import sys
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RunResult:
    log_file: Path | None
    backgrounded: bool
    process_id: int | None
    return_code: int | None
    output: str


def _spawn(command: str, log_fd: int, cwd: Path | None) -> int:
    """Fork once, then exec Bash in a new session with file-backed output."""
    pid = os.fork()
    if pid:
        return pid

    try:
        os.setsid()
        null_fd = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null_fd, 0)
        os.dup2(log_fd, 1)
        os.dup2(log_fd, 2)
        if null_fd > 2:
            os.close(null_fd)
        if log_fd > 2:
            os.close(log_fd)
        if cwd is not None:
            os.chdir(cwd)
        os.execv("/bin/bash", ["/bin/bash", "-c", command])
    except OSError as error:
        try:
            os.write(2, f"agent-bash: {error}\n".encode("utf-8", errors="replace"))
        finally:
            os._exit(127)
    os._exit(127)


def _wait_for_exit(pid: int, timeout_seconds: float) -> int | None:
    deadline = time.monotonic() + timeout_seconds
    # Wait for Bash itself, not EOF on a pipe that a grandchild can keep open.
    # Always reap with waitpid: registration can race a fast exit, and a
    # notification can arrive slightly before the exit status is available.
    try:
        if hasattr(os, "pidfd_open"):
            fd = os.pidfd_open(pid)
            try:
                poller = select.poll()
                poller.register(fd, select.POLLIN)
                poller.poll(max(0, math.ceil((deadline - time.monotonic()) * 1000)))
            finally:
                os.close(fd)
        elif hasattr(select, "kqueue") and hasattr(select, "KQ_NOTE_EXIT"):
            with closing(select.kqueue()) as queue:
                event = select.kevent(
                    pid, filter=select.KQ_FILTER_PROC,
                    flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                    fflags=select.KQ_NOTE_EXIT,
                )
                queue.control([event], 1, max(0, deadline - time.monotonic()))
    except (OSError, OverflowError):
        # Older kernels, sandbox restrictions or a timeout outside the native
        # range: keep the original deadline and fall back to bounded polling.
        pass

    delay = 0.001
    while True:
        finished_pid, status = os.waitpid(pid, os.WNOHANG)
        if finished_pid == pid:
            return os.waitstatus_to_exitcode(status)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(delay, remaining))
        delay = min(0.02, delay * 2)


def run_bash(
    command: str,
    *,
    timeout_seconds: float = 30.0,
    async_mode: bool = False,
    cwd: Path | None = None,
    log_dir: Path | None = None,
    max_bytes: int | None = None,
) -> RunResult:
    """Run a non-interactive shell command, preserving timed-out processes."""
    if os.name != "posix":
        raise RuntimeError("the reference Bash runner requires a POSIX host")
    if not command.strip():
        raise ValueError("command must not be empty")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be finite and greater than zero")
    if max_bytes is not None and max_bytes < 1:
        raise ValueError("max_bytes must be positive")

    if log_dir is None:
        configured_log_dir = os.environ.get("AGENT_BASH_LOG_DIR")
        log_dir = (
            Path(configured_log_dir).expanduser()
            if configured_log_dir
            else Path.home() / ".cache" / "agents-md" / "processes"
        )
    log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

    log_fd, log_name = tempfile.mkstemp(
        prefix="agent-bash-", suffix=".log", dir=log_dir
    )
    log_file = Path(log_name).resolve()
    with os.fdopen(log_fd, "rb") as log:
        try:
            process_id = _spawn(command, log_fd, cwd)
        except OSError:
            log_file.unlink(missing_ok=True)
            raise
        return_code = None if async_mode else _wait_for_exit(process_id, timeout_seconds)
        if return_code is None:
            return RunResult(log_file, True, process_id, None, "")

        size = os.fstat(log_fd).st_size
        # Read from the original descriptor. Keep the private log for large results.
        if max_bytes is not None and size > max_bytes:
            head = max_bytes // 2
            first = os.pread(log_fd, head, 0)
            last = os.pread(log_fd, max_bytes - head, size - (max_bytes - head))
            preview = first.decode(errors="replace") + "\n…\n" + last.decode(errors="replace")
            return RunResult(log_file, False, None, return_code, preview)
        output = os.pread(log_fd, size, 0).decode(errors="replace")
    log_file.unlink(missing_ok=True)
    return RunResult(None, False, None, return_code, output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="seconds to wait before detaching the process (default: 30)",
    )
    parser.add_argument(
        "--async",
        dest="async_mode",
        action="store_true",
        help="detach immediately and return a PID and local log path",
    )
    parser.add_argument("--cwd", type=Path, help="working directory for the command")
    parser.add_argument("--max-bytes", type=int, default=12000,
                        help="preview bytes for completed commands; 0 returns full output")
    parser.add_argument(
        "--log-dir", type=Path, help="directory for local stdout/stderr logs"
    )
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="shell command, usually after --",
    )
    args = parser.parse_args(argv)
    command_parts = args.command[1:] if args.command[:1] == ["--"] else args.command
    if len(command_parts) == 1:
        command = command_parts[0]
    else:
        import shlex

        command = shlex.join(command_parts)
    if not command:
        parser.error("provide a shell command after --")

    try:
        result = run_bash(
            command,
            timeout_seconds=args.timeout,
            async_mode=args.async_mode,
            cwd=args.cwd,
            log_dir=args.log_dir,
            max_bytes=args.max_bytes or None,
        )
    except (OSError, RuntimeError, ValueError) as error:
        print(f"agent-bash: {error}", file=sys.stderr)
        return 2

    if result.backgrounded:
        import json

        print(
            json.dumps(
                {
                    "status": "backgrounded",
                    "pid": result.process_id,
                    "log_file": str(result.log_file),
                }
            )
        )
        return 0

    sys.stdout.write(result.output)
    if result.log_file:
        print(f"\nTruncated; full output: {result.log_file}", file=sys.stderr)
    return result.return_code if result.return_code is not None else 0


if __name__ == "__main__":
    raise SystemExit(main())
