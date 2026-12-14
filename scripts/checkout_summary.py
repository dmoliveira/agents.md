"""Summarize local Git checkouts in argument order without listing changed paths."""

from __future__ import annotations

import argparse
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__:
    from .check_lanes import GIT_OVERRIDES, MAX_WORKERS, git
else:
    from check_lanes import GIT_OVERRIDES, MAX_WORKERS, git


def summarize(root: Path) -> str:
    if not (root / ".git").exists():
        raise ValueError("expected a Git worktree root")
    raw = git(root, "status", "--porcelain=v2", "--branch", "--ahead-behind", "-z",
              "--no-renames", "--untracked-files=all", "--ignore-submodules=none", "--", ".")
    headers = {}
    counts = {"staged": 0, "unstaged": 0, "untracked": 0, "conflicts": 0}
    for record in raw.split(b"\0"):
        if record.startswith(b"# branch."):
            key, _, value = record.removeprefix(b"# branch.").partition(b" ")
            headers[key] = ascii(os.fsdecode(value))[1:-1]
        elif record.startswith(b"? "):
            counts["untracked"] += 1
        elif record.startswith(b"u "):
            counts["conflicts"] += 1
        elif record.startswith(b"1 ") and record[4:5] == b" ":
            # XY can count in both layers, including a worktree reversal.
            counts["staged"] += record[2:3] != b"."
            counts["unstaged"] += record[3:4] != b"."
        elif record and not record.startswith(b"# "):
            raise ValueError("unexpected Git status entry")
    if not headers.get(b"head") or not headers.get(b"oid"):
        raise ValueError("missing Git branch information")
    tracking = "no-upstream"
    if upstream := headers.get(b"upstream"):
        # An upstream name can survive deletion of its local tracking ref.
        tracking = f"vs {upstream} {headers.get(b'ab', '?')}"
    pending = " ".join(f"{key}={n}" for key, n in counts.items() if n)
    return f"{headers[b'head']} {headers[b'oid']} {tracking} {pending or 'clean'}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path, help=f"one to {MAX_WORKERS} Git worktree roots")
    args = parser.parse_args()
    if len(args.roots) > MAX_WORKERS:
        parser.error(f"use at most {MAX_WORKERS} checkouts")
    if GIT_OVERRIDES.intersection(os.environ):
        parser.error("run without Git repository or index overrides")

    # Collect the whole batch before publishing a handoff.
    rows = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        try:
            for line in pool.map(summarize, args.roots):
                rows.append(f"{len(rows) + 1}: {line}")
        except ValueError as error:
            parser.error(f"checkout {len(rows) + 1}: {error}")
        except (OSError, RuntimeError, subprocess.SubprocessError):
            parser.error(f"checkout {len(rows) + 1}: could not read Git status")
    print(*rows, sep="\n")


if __name__ == "__main__":
    main()
