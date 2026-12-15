"""Check an activated two-parent merge against a saved pre-merge gh pr view JSON response."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__:
    from .check_lanes import GIT_OVERRIDES, git
else:
    from check_lanes import GIT_OVERRIDES, git


class Mismatch(ValueError):
    """Only these fixed diagnostics may be shown to the caller."""


def unique_object(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Mismatch("duplicate JSON key")
    return result


def read_object(path: Path) -> dict:
    if not path.is_file():
        raise Mismatch("expected a JSON file")
    value = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise Mismatch("expected a JSON object")
    return value


def file_digest(root: Path, name: str, entry: str) -> str:
    """Hash a regular file named by Git, without following linked paths."""
    path = root / name
    if not path.is_relative_to(root) or path.resolve() != path or not path.is_file():
        raise Mismatch(f"invalid file or digest at {entry}")
    with path.open("rb") as file:
        digest = hashlib.sha256()
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_bytes(root: Path, digests: dict, label: str) -> None:
    for index, (name, expected) in enumerate(digests.items(), 1):
        entry = f"{label} entry {index}"
        if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
            raise Mismatch(f"invalid file or digest at {entry}")
        if file_digest(root, name, entry) != expected:
            raise Mismatch(f"file digest differs at {label} entry {index}")


def expectation(pr: Path, merge: str) -> tuple[int, str, str, str, set[str]]:
    data = read_object(pr)
    number, branch = data["number"], data["baseRefName"]
    base, head = data["baseRefOid"], data["headRefOid"]
    if (data["state"] != "OPEN" or type(number) is not int or number < 1
            or not isinstance(branch, str) or not branch):
        raise Mismatch("expected an open PR snapshot from before the merge")
    if len(merge) not in (40, 64) or not all(
        isinstance(oid, str) and len(oid) == len(merge) and re.fullmatch("[0-9a-f]+", oid)
        for oid in (merge, base, head)
    ):
        raise Mismatch("expected full merge, base and head IDs")
    files = data["files"]
    if not isinstance(files, list) or type(data["changedFiles"]) is not int or len(files) != data["changedFiles"]:
        raise Mismatch("incomplete PR file list")
    paths = {item["path"] for item in files}
    if len(paths) != len(files) or not all(isinstance(p, str) and p for p in paths):
        raise Mismatch("invalid PR file list")
    return number, branch, base, head, paths


def check(root: Path, pr: Path, merge: str, *, digests: Path | None = None, preserve: Path | None = None) -> str:
    if GIT_OVERRIDES.intersection(os.environ):
        raise Mismatch("run without Git repository or index overrides")
    root = root.resolve(strict=True)
    number, branch, base, head, paths = expectation(pr, merge)
    tested = read_object(digests) if digests else {}
    kept = read_object(preserve) if preserve else {}
    if digests and (not tested or not tested.keys() <= paths):
        raise Mismatch("expected digests for changed PR paths")

    # Pin object reads to the supplied IDs. Read the stored parent headers,
    # not revision-walk parents affected by grafts or shallow boundaries.
    def read(*args: str) -> bytes:
        return git(root, "--no-replace-objects", *args)

    with ThreadPoolExecutor(max_workers=4) as pool:
        refs = pool.submit(read, "rev-parse", "--show-toplevel", "HEAD", "@{u}", head + "^{tree}")
        commit = pool.submit(read, "cat-file", "commit", merge)
        delta = pool.submit(read, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
                            "--no-textconv", "--ignore-submodules=none", base, merge, "--", ".")
        status = pool.submit(read, "status", "--porcelain=v2", "--branch", "-z", "--no-ahead-behind",
                             "--no-renames", "--untracked-files=all", "--ignore-submodules=none", "--", ".")
    top, current, upstream, tree = refs.result().removesuffix(b"\n").rsplit(b"\n", 3)
    if Path(os.fsdecode(top)).resolve() != root or current != merge.encode() or upstream != current:
        raise Mismatch("expected the checkout root, HEAD and local upstream at the merge")
    headers = commit.result().split(b"\n\n", 1)[0].split(b"\n")
    if [h for h in headers if h.startswith(b"parent ")] != [b"parent " + oid.encode() for oid in (base, head)]:
        raise Mismatch("merge parents differ from the PR base and head")
    if headers[0] != b"tree " + tree:
        raise Mismatch("merge tree differs from the PR head")
    if {os.fsdecode(p) for p in delta.result().split(b"\0") if p} != paths:
        raise Mismatch("merge paths differ from the PR file list")

    records = status.result().split(b"\0")
    if b"# branch.head " + os.fsencode(branch) not in records or b"# branch.oid " + current not in records:
        raise Mismatch("expected the PR base branch at the merge")
    if any(row and not row.startswith((b"# ", b"? ")) for row in records):
        raise Mismatch("pending tracked changes")
    if {os.fsdecode(row[2:]) for row in records if row.startswith(b"? ")} != kept.keys():
        raise Mismatch("unexpected or missing untracked files")
    # Only open filenames independently confirmed by Git.
    verify_bytes(root, tested, "--digests")
    verify_bytes(root, kept, "--preserve")
    return (f"PR #{number} branch={ascii(branch)[1:-1]} merge={merge} parents=match tree=head "
            f"upstream=match paths={len(paths)} digests={len(tested)} preserved={len(kept)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("root", type=Path, help="active Git worktree root")
    parser.add_argument("pr", type=Path, help="raw open PR snapshot including changedFiles and files")
    parser.add_argument("merge", help="full merge commit ID returned by the host")
    parser.add_argument("--digests", type=Path, help="tested PR path to SHA-256 JSON map")
    parser.add_argument("--preserve", type=Path, help="complete untracked path to SHA-256 JSON map")
    args = parser.parse_args()
    try:
        print(check(**vars(args)))
    except Mismatch as error:
        parser.error(str(error))
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        parser.error("could not verify Git checkout, PR snapshot or digests")


if __name__ == "__main__":
    main()
