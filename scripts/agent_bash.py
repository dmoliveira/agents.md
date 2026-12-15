"""Run a Bash command and detach it with a local log when requested or timed out."""

from __future__ import annotations

import argparse
import math
import os
import select
import stat
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from . import output_views as views
else:
    import output_views as views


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


@contextmanager
def _open_log(path: Path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("expected a regular log file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("expected a regular log file")
        yield stream.fileno()


def _preview(fd: int, budget: int | None, view: str, fields: list[str] | None,
             previous: bytes | None, *, succeeded: bool = False) -> tuple[str, bool]:
    """Return the preview and whether the original log is needed for expansion."""
    size = os.fstat(fd).st_size
    if view != "raw" and budget and (size or previous is not None or view in {"unittest", "pr", "ci-brief"}):
        if size <= views.MAX_SCAN:
            data = os.pread(fd, size, 0)
            output = views.format_view(data, view, budget, fields=fields or [], previous=previous)
            # The line-oriented view drops one final LF. Compare bytes so
            # ANSI stripping, CRLF and UTF-8 replacement still keep a log.
            complete = (succeeded and view == "checks" and previous is None
                        and len(data) == size <= budget and data.removesuffix(b"\n") == output.encode())
            return output, not complete
        if view in {"json", "pr", "unittest", "ci-brief"} or previous is not None:
            return "View exceeds 4 MiB scan limit; inspect the full log."[:budget], True
    encoded = None
    if budget is None or size <= budget:
        text = os.pread(fd, size, 0).decode(errors="replace")
        if budget is None:
            return text, False
        encoded = text.encode()
        if len(encoded) <= budget:
            return text, False
    # Include the marker and any UTF-8 replacement characters in the budget.
    marker = "\n…\n" if budget >= 7 else ""
    remaining = budget - len(marker.encode())
    head = remaining // 2
    tail = remaining - head
    if encoded is not None:
        first, last = encoded[:head], encoded[-tail:]
    else:
        first = os.pread(fd, head, 0).decode(errors="replace").encode()[:head]
        last = os.pread(fd, tail, size - tail).decode(errors="replace").encode()[-tail:]
    return first.decode(errors="ignore") + marker + last.decode(errors="ignore"), True


def run_bash(
    command: str,
    *,
    timeout_seconds: float = 30.0,
    async_mode: bool = False,
    cwd: Path | None = None,
    log_dir: Path | None = None,
    max_bytes: int | None = None,
    view: str = "raw",
    fields: list[str] | None = None,
    previous: bytes | None = None,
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
    if view not in {"raw", "diff", "matches", "checks", "unittest", "ci", "ci-brief", "actions", "pr", "json"}:
        raise ValueError("invalid view")
    if view != "raw" and max_bytes is None:
        raise ValueError("filtered output needs a positive byte budget")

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
    with os.fdopen(log_fd, "rb"):
        try:
            process_id = _spawn(command, log_fd, cwd)
        except OSError:
            log_file.unlink(missing_ok=True)
            raise
        return_code = None if async_mode else _wait_for_exit(process_id, timeout_seconds)
        if return_code is None:
            return RunResult(log_file, True, process_id, None, "")

        output, keep = _preview(log_fd, max_bytes, view, fields, previous, succeeded=return_code == 0)
        if keep:
            return RunResult(log_file, False, None, return_code, output)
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
    parser.add_argument("--view", choices=["raw", "auto", "checks", "unittest", "ci", "ci-brief",
                                           "actions", "pr", "matches", "diff", "json"],
                        default="raw", help="optional command output projection; auto needs literal argv")
    parser.add_argument("--fields", help="comma-separated top-level JSON fields (default: keys only)")
    parser.add_argument("--from-log", type=Path, help="preview a saved log without starting a command")
    parser.add_argument("--failure", type=int, metavar="N", help="show numbered unittest failure N from --from-log")
    parser.add_argument("--failure-start", type=int, metavar="N", help="start the unittest index at failure N")
    parser.add_argument("--match-file", type=int, metavar="N", help="replay numbered search file N from --from-log")
    parser.add_argument("--match-start", type=int, metavar="N", help="first file, or first hit inside --match-file")
    parser.add_argument("--diff-file", type=int, metavar="N", help="replay Git file section N from --from-log")
    parser.add_argument("--diff-hunk", type=int, metavar="ROW", help="limit --diff-file to the hunk starting at this patch row")
    parser.add_argument("--diff-start", type=int, metavar="N", help="first file, or patch row inside --diff-file")
    parser.add_argument("--since-log", type=Path, help="compare check diagnostics with this earlier log")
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
    if args.failure is not None and (not args.from_log or args.failure < 1 or args.view not in {"raw", "checks"}
                                     or args.since_log or args.fields is not None):
        parser.error("--failure needs --from-log and a positive index, without other projections")
    matches = args.match_file is not None or args.match_start is not None
    if args.failure_start is not None and (not args.from_log or args.view not in {"raw", "unittest"}
                                           or args.failure is not None or matches or args.failure_start < 1
                                           or args.max_bytes < 128):
        parser.error("--failure-start needs --from-log, a positive index, at least 128 bytes and no other selectors")
    if matches and (not args.from_log or args.view not in {"raw", "matches"} or args.failure is not None
                    or args.since_log or args.fields is not None or args.max_bytes < 128):
        parser.error("match selectors require --from-log, at least 128 bytes and no other projections")
    if args.diff_hunk is not None and (args.diff_file is None or args.diff_hunk < 1):
        parser.error("--diff-hunk needs --diff-file and a positive patch row")
    diff = args.diff_file is not None or args.diff_start is not None
    if diff and (not args.from_log or args.view not in {"raw", "diff"} or matches or args.failure is not None
                 or args.failure_start is not None or args.since_log or args.fields is not None or args.max_bytes < 128):
        parser.error("diff selectors require --from-log, at least 128 bytes and no other projections")
    if args.from_log:
        if command_parts or args.async_mode or args.cwd or args.log_dir:
            parser.error("--from-log cannot run a command or use execution options")
        if args.view == "auto" or args.max_bytes < 1:
            parser.error("--from-log needs a positive byte budget and a concrete view")
    elif not command:
        parser.error("provide a shell command after --")
    view = views.choose_view(command_parts) if args.view == "auto" else args.view
    if args.fields is not None and view != "json":
        parser.error("--fields requires --view json")
    if args.since_log and view != "checks":
        parser.error("--since-log requires the checks view")
    fields = [k.strip() for k in args.fields.split(",")] if args.fields else []

    try:
        previous = None
        if args.since_log:
            with _open_log(args.since_log) as prior:
                previous = os.pread(prior, views.MAX_SCAN + 1, 0)
            if len(previous) > views.MAX_SCAN:
                raise ValueError("previous log exceeds 4 MiB scan limit")
        if args.from_log:
            with _open_log(args.from_log) as fd:
                if args.failure is not None or args.failure_start is not None:
                    output = views.format_failure(os.pread(fd, views.MAX_SCAN + 1, 0), args.failure or args.failure_start,
                                                  args.max_bytes, index=args.failure_start is not None)
                elif matches:
                    output = views.format_matches(os.pread(fd, views.MAX_SCAN + 1, 0), args.max_bytes,
                                                  file=args.match_file, start=args.match_start)
                elif diff:
                    output = views.format_diff(os.pread(fd, views.MAX_SCAN + 1, 0), args.max_bytes,
                                               file=args.diff_file, hunk=args.diff_hunk, start=args.diff_start)
                else:
                    output, _ = _preview(fd, args.max_bytes, view, fields, previous)
            sys.stdout.write(output)
            return 0
        result = run_bash(
            command,
            timeout_seconds=args.timeout,
            async_mode=args.async_mode,
            cwd=args.cwd,
            log_dir=args.log_dir,
            max_bytes=args.max_bytes or None,
            view=view,
            fields=fields,
            previous=previous,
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

    if result.log_file:
        # Clients can shorten tool results from the end at a checkpoint.
        # Emit the replay path first even with unbuffered or very large stdout.
        label = "Truncated" if view == "raw" else f"Preview ({view})"
        print(f"{label}; full output: {result.log_file}", file=sys.stderr, flush=True)
    sys.stdout.write(result.output)
    return result.return_code if result.return_code is not None else 0


if __name__ == "__main__":
    raise SystemExit(main())
