"""Summarize local Git checkouts in argument order without listing changed paths."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

if __package__:
    from .check_lanes import GIT_OVERRIDES, MAX_WORKERS, git
else:
    from check_lanes import GIT_OVERRIDES, MAX_WORKERS, git


def display(value: bytes) -> str:
    return ascii(os.fsdecode(value))[1:-1]


def advertised(root: Path, remote: str, ref: bytes) -> bytes | None:
    """Git matches patterns against ref tails, even for a full refs/heads/... pattern."""
    raw = git(root, "ls-remote", "--heads", "--refs", "--", remote, os.fsdecode(ref))
    found = None
    for line in raw.splitlines():
        oid, _, name = line.partition(b"\t")
        if (not name.startswith(b"refs/heads/") or not oid.strip(b"0")
                or not re.fullmatch(rb"[a-f0-9]{40}(?:[a-f0-9]{24})?", oid)):
            raise ValueError("invalid remote response")
        if name == ref:
            if found is not None:
                raise ValueError("invalid remote response")
            found = oid
    return found


def remote_status(root: Path, headers: dict[bytes, bytes], remote: str) -> str:
    if not headers.get(b"upstream") or headers[b"oid"] == b"(initial)":
        return "remote=skipped"
    # Let Git resolve the fetch refspec. The upstream display name can be
    # disambiguated, and neither branch has to share the other's name.
    head = "refs/heads/" + os.fsdecode(headers[b"head"])
    fields = git(root, "for-each-ref", "--count=1", "--format=%(HEAD)%09%(objectname)%09%(upstream:short)"
                 "%09%(upstream:remotename)%09%(upstream:remoteref)%09%(upstream)", "--", head)
    parts = fields.removesuffix(b"\n").split(b"\t")
    if len(parts) != 6 or parts[:3] != [b"*", headers[b"oid"], headers[b"upstream"]]:
        raise ValueError("branch or upstream changed during status")
    name, ref, tracking = parts[3:]
    if name != os.fsencode(remote) or not ref.startswith(b"refs/heads/"):
        return "remote=skipped"
    target = name + b"/" + ref.removeprefix(b"refs/heads/")
    prefix = "" if target == headers[b"upstream"] else f"target={display(target)} "
    # A zero distance already identifies the local tracking tip.
    cached = None
    if headers.get(b"ab") == b"+0 -0":
        cached = headers[b"oid"]
    elif b"ab" in headers:
        cached = git(root, "show-ref", "--verify", "--hash", "--", os.fsdecode(tracking)).strip()
    try:
        live = advertised(root, remote, ref)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("could not read remote branches") from None
    if live is None:
        return prefix + "remote=unlisted"
    if live == cached:
        return prefix + "tracking=current"
    state = "unknown" if cached is None else "stale"
    return prefix + f"tracking={state} live={live.decode('ascii')}"


def summarize(root: Path, *, remote: str | None = None) -> str:
    if not (root / ".git").exists():
        raise ValueError("expected a Git worktree root")
    raw = git(root, "status", "--porcelain=v2", "--branch", "--ahead-behind", "-z",
              "--no-renames", "--untracked-files=all", "--ignore-submodules=none", "--", ".")
    headers = {}
    counts = {"staged": 0, "unstaged": 0, "untracked": 0, "conflicts": 0}
    for record in raw.split(b"\0"):
        if record.startswith(b"# branch."):
            key, _, value = record.removeprefix(b"# branch.").partition(b" ")
            headers[key] = value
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
    suffix = " " + remote_status(root, headers, remote) if remote else ""
    tracking = "no-upstream"
    if upstream := headers.get(b"upstream"):
        # An upstream name can survive deletion of its local tracking ref.
        tracking = f"vs {display(upstream)} {display(headers.get(b'ab', b'?'))}"
    pending = " ".join(f"{key}={n}" for key, n in counts.items() if n)
    return f"{display(headers[b'head'])} {display(headers[b'oid'])} {tracking} {pending or 'clean'}{suffix}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--remote", metavar="NAME", help="check upstream branches on this named remote without fetching")
    parser.add_argument("roots", nargs="+", type=Path, help=f"one to {MAX_WORKERS} Git worktree roots")
    args = parser.parse_args()
    if len(args.roots) > MAX_WORKERS:
        parser.error(f"use at most {MAX_WORKERS} checkouts")
    if args.remote is not None and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", args.remote):
        parser.error("expected a simple remote name such as origin")
    if GIT_OVERRIDES.intersection(os.environ):
        parser.error("run without Git repository or index overrides")

    # Collect the whole batch before publishing a handoff.
    rows = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        try:
            for line in pool.map(partial(summarize, remote=args.remote), args.roots):
                rows.append(f"{len(rows) + 1}: {line}")
        except ValueError as error:
            parser.error(f"checkout {len(rows) + 1}: {error}")
        except (OSError, RuntimeError, subprocess.SubprocessError):
            parser.error(f"checkout {len(rows) + 1}: could not read Git status")
    print(*rows, sep="\n")


if __name__ == "__main__":
    main()
