"""Read-only Git preflight and diff check for explicitly requested parallel writers."""

from __future__ import annotations

import argparse
import os
import subprocess
import unicodedata
from contextlib import closing
from pathlib import Path

MAX_WORKERS = 8
GIT_OVERRIDES = {
    "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE",
}


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "--no-pager", "--no-optional-locks", "-c", "core.fsmonitor=false",
         "-c", "core.hooksPath=/dev/null", *args],
        cwd=root, timeout=10, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=dict(os.environ, GIT_EDITOR="true", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1"),
    )


def identity(root: Path) -> Path:
    paths = git(root, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    # rev-parse doesn't support NUL separation. Only accept two unambiguous paths.
    parts = paths.removesuffix(b"\n").split(b"\n")
    if len(parts) != 2 or Path(os.fsdecode(parts[0])).resolve() != root:
        raise ValueError("run from a Git root and name each worker root")
    return Path(os.fsdecode(parts[1])).resolve(strict=True)


def claim(raw: str) -> Path:
    path = Path(raw)
    if (path.is_absolute() or not path.parts or ".." in path.parts
            or any(c in raw for c in "*?[]") or ".git" in path.parts):
        raise ValueError("use literal relative file or directory paths")
    return path


def folded(path: Path) -> Path:
    return Path(unicodedata.normalize("NFC", str(path)).casefold())


def snapshot(root: Path) -> tuple[str, bytes, set[Path]]:
    """Read the branch and both local change layers in the same Git call."""
    raw = git(root, "status", "--porcelain=v2", "--branch", "--no-ahead-behind",
              "--no-renames", "--untracked-files=all", "-z", "--", ".")
    head, branch = "", b""
    paths = set()
    for record in raw.split(b"\0"):
        if record.startswith(b"# branch.oid "):
            head = record.removeprefix(b"# branch.oid ").decode("ascii")
        elif record.startswith(b"# branch.head "):
            branch = record.removeprefix(b"# branch.head ")
        elif not record or record.startswith(b"# "):
            continue
        elif record.startswith(b"? "):
            paths.add(Path(os.fsdecode(record[2:])))
        elif record.startswith(b"u "):
            raise ValueError("resolve unmerged paths first")
        else:
            # Split only the fixed fields, preserving spaces and newlines in paths.
            fields = record.split(b" ", 8)
            if len(fields) != 9 or fields[0] != b"1" or not fields[8]:
                raise ValueError("unexpected Git status entry")
            paths.add(Path(os.fsdecode(fields[8])))
    if not head or head == "(initial)" or not branch:
        raise ValueError("each worktree needs an existing commit")
    return head, branch, paths


def committed_paths(root: Path, base: str, head: str) -> set[Path]:
    # An index reversal must not erase an out-of-scope committed edit.
    git(root, "merge-base", "--is-ancestor", base, head)
    paths = git(root, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
                "--no-textconv", base, head, "--", ".")
    return {Path(os.fsdecode(p)) for p in paths.split(b"\0") if p}


def writer_snapshots(parent: Path, repo: Path, lanes: list[list[str]], verify: str | None):
    """Read each writer independently, returning results and errors in lane order."""
    def read(lane: list[str]):
        directory, *entries = lane
        root = Path(directory).resolve(strict=True)
        if root == parent or identity(root) != repo:
            raise ValueError("each writer needs a distinct worktree of this repository")
        head, branch, actual = snapshot(root)
        delta = None
        if pool and verify is not None and head != verify:
            # Only the parent waits on these futures, in input order, after
            # checking branch and path ownership. No worker waits on the pool.
            delta = pool.submit(committed_paths, root, verify, head)
        return root, entries, head, branch, actual, delta

    if len(lanes) == 1:
        pool = None
        yield from map(read, lanes)
        return

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(4, len(lanes))) as pool:
        yield from pool.map(read, lanes)


def check(parent: Path, lanes: list[list[str]], shared: list[str], verify: str | None, *, tips: bool = False) -> str:
    if not 1 <= len(lanes) <= MAX_WORKERS:
        raise ValueError(f"use 1 to {MAX_WORKERS} workers")
    if tips and verify is None:
        raise ValueError("--tips requires --verify")
    # An inherited index can make all worktrees appear to have the parent's
    # staged content. Don't silently choose between two different snapshots.
    if GIT_OVERRIDES.intersection(os.environ):
        raise ValueError("run lane checks without Git repository or index overrides")
    repo = identity(parent)
    base, parent_branch, pending = snapshot(parent)
    if verify is not None and verify != base:
        raise ValueError("parent moved; recheck the integration base")
    reserved = [folded(claim(p)) for p in shared]
    reserved.extend(folded(p) for p in pending)
    roots = {parent}
    branches = {b"(detached)", b"main", b"master", parent_branch}
    counts = []
    details = []
    # Close the pool even when a caller keeps the validation traceback.
    with closing(writer_snapshots(parent, repo, lanes, verify)) as states:
        for root, entries, head, branch, actual, delta in states:
            if root in roots:
                raise ValueError("each writer needs a distinct worktree of this repository")
            roots.add(root)
            if branch in branches:
                raise ValueError("each writer needs a distinct task branch")
            branches.add(branch)
            if not entries:
                raise ValueError("missing worker paths")
            owned = [claim(p) for p in entries]
            for path in owned:
                if (root / path).resolve() != root / path:
                    raise ValueError("linked paths cannot be reserved")
                key = folded(path)
                if any(key.is_relative_to(p) or p.is_relative_to(key) for p in reserved):
                    raise ValueError("overlapping worker, parent or shared path")
            reserved.extend(folded(p) for p in owned)
            if verify is None and (head != base or actual):
                raise ValueError("start each worker clean at the parent's HEAD")
            if verify is not None:
                committed = set()
                if head != base:
                    committed = delta.result() if delta else committed_paths(root, base, head)
                if tips:
                    # Count each layer before merging: a path may occur in both.
                    details.append(f"lane={len(counts) + 1} head={head} committed={len(committed)} pending={len(actual)}")
                actual.update(committed)
                outside = [p for p in actual if not any(p.is_relative_to(o) for o in owned)]
                if outside:
                    raise ValueError(f"worker {len(counts) + 1}: {len(outside)} out-of-scope paths")
            counts.append(len(actual))
    summary = f"base={base} changed={','.join(map(str, counts))}"
    return "\n".join([summary, *details])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", nargs="+", action="append", required=True,
                        help=f"WORKTREE PATH [PATH ...], repeat for up to {MAX_WORKERS} writers")
    parser.add_argument("--shared", nargs="+", default=[], help="extra parent-owned paths")
    parser.add_argument("--verify", metavar="BASE_SHA", help="check resulting diffs against preflight SHA")
    parser.add_argument("--tips", action="store_true", help="include verified writer HEADs and per-layer path counts")
    args = parser.parse_args()
    try:
        print(check(Path.cwd().resolve(), args.lane, args.shared, args.verify, tips=args.tips))
    except ValueError as error:
        parser.error(str(error))
    except (OSError, RuntimeError, subprocess.SubprocessError):
        parser.error("could not verify Git worktrees and ancestry")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
