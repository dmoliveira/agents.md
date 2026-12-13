"""Read-only Git preflight and diff check for explicitly requested parallel writers."""

from __future__ import annotations

import argparse
import os
import subprocess
import unicodedata
from pathlib import Path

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
    top = os.fsdecode(git(root, "rev-parse", "--show-toplevel").removesuffix(b"\n"))
    if Path(top).resolve() != root:
        raise ValueError("run from a Git root and name each worker root")
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(os.fsdecode(common.removesuffix(b"\n"))).resolve()


def claim(raw: str) -> Path:
    path = Path(raw)
    if (path.is_absolute() or not path.parts or ".." in path.parts
            or any(c in raw for c in "*?[]") or ".git" in path.parts):
        raise ValueError("use literal relative file or directory paths")
    return path


def folded(path: Path) -> Path:
    return Path(unicodedata.normalize("NFC", str(path)).casefold())


def changes(root: Path, base: str) -> set[Path]:
    # Compare committed, index and working states separately. A later
    # reversal in another layer must not hide an out-of-scope edit.
    paths = set()
    for refs in (["--cached", base], [base, "HEAD"]):
        raw = git(root, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
                  "--no-textconv", *refs, "--", ".")
        paths.update(Path(os.fsdecode(p)) for p in raw.split(b"\0") if p)
    status = git(root, "status", "--porcelain=v1", "--no-renames", "--untracked-files=all", "-z", "--", ".")
    for record in status.split(b"\0"):
        if record:
            if record[0:2] in {b"DD", b"AA"} or b"U" in record[:2]:
                raise ValueError("resolve unmerged paths first")
            paths.add(Path(os.fsdecode(record[3:])))
    return paths


def check(parent: Path, lanes: list[list[str]], shared: list[str], verify: str | None) -> str:
    if not 1 <= len(lanes) <= 2:
        raise ValueError("use one or two workers")
    # An inherited index can make all worktrees appear to have the parent's
    # staged content. Don't silently choose between two different snapshots.
    if GIT_OVERRIDES.intersection(os.environ):
        raise ValueError("run lane checks without Git repository or index overrides")
    repo = identity(parent)
    base = git(parent, "rev-parse", "HEAD").decode().strip()
    if verify is not None and verify != base:
        raise ValueError("parent moved; recheck the integration base")
    reserved = [folded(claim(p)) for p in shared]
    reserved.extend(folded(p) for p in changes(parent, base))
    roots = {parent}
    branches = {b"", b"main", b"master", git(parent, "branch", "--show-current").strip()}
    counts = []
    for directory, *entries in lanes:
        root = Path(directory).resolve(strict=True)
        if root in roots or identity(root) != repo:
            raise ValueError("each writer needs a distinct worktree of this repository")
        roots.add(root)
        branch = git(root, "branch", "--show-current").strip()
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
        head = git(root, "rev-parse", "HEAD").decode().strip()
        actual = changes(root, base)
        if verify is None and (head != base or actual):
            raise ValueError("start each worker clean at the parent's HEAD")
        if verify is not None:
            git(root, "merge-base", "--is-ancestor", base, head)
            outside = [p for p in actual if not any(p.is_relative_to(o) for o in owned)]
            if outside:
                raise ValueError(f"worker {len(counts) + 1}: {len(outside)} out-of-scope paths")
        counts.append(len(actual))
    return f"base={base} changed={','.join(map(str, counts))}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", nargs="+", action="append", required=True, help="WORKTREE PATH [PATH ...]")
    parser.add_argument("--shared", nargs="+", default=[], help="extra parent-owned paths")
    parser.add_argument("--verify", metavar="BASE_SHA", help="check resulting diffs against preflight SHA")
    args = parser.parse_args()
    try:
        print(check(Path.cwd().resolve(), args.lane, args.shared, args.verify))
    except ValueError as error:
        parser.error(str(error))
    except (OSError, RuntimeError, subprocess.SubprocessError):
        parser.error("could not verify Git worktrees and ancestry")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
