"""Save tested and pre-existing untracked file hashes for check_merge.py."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__:
    from .check_lanes import GIT_OVERRIDES, git, identity
    from .check_merge import Mismatch, file_digest
else:
    from check_lanes import GIT_OVERRIDES, git, identity
    from check_merge import Mismatch, file_digest


def capture(root: Path, names: list[str] | None, output: Path) -> dict[str, str]:
    root = root.resolve(strict=True)
    common = identity(root)
    if output.is_relative_to(root) or output.is_relative_to(common):
        raise Mismatch("save the maps outside the source checkouts and Git directories")
    # Explicit paths may include new files that have not been staged yet.
    # Pass them literally, and require Git's exact repository-relative names.
    options = ["--others", "--exclude-standard", "-z"]
    if names is not None:
        options.append("--cached")
    raw = git(root, "--literal-pathspecs", "ls-files", *options, "--", *(names or ["."]))
    files = sorted(os.fsdecode(p) for p in raw.split(b"\0") if p)
    if names is not None and (len(set(names)) != len(names) or files != sorted(names)):
        raise Mismatch("expected distinct, literal tracked or non-ignored file paths")
    label = "tested" if names is not None else "untracked"
    return {name: file_digest(root, name, f"{label} entry {i}") for i, name in enumerate(files, 1)}


def save(output: Path, maps: dict[str, dict[str, str]]) -> None:
    # Do not overwrite a previous run's evidence, even an empty directory.
    output.mkdir(mode=0o700)
    written = []
    try:
        for name, data in maps.items():
            path = output / name
            fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
            written.append(path)
            with os.fdopen(fd, "w", encoding="ascii") as stream:
                json.dump(data, stream, separators=(",", ":"))
                stream.write("\n")
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        output.rmdir()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, help="Git root for tested paths (default: current directory)")
    parser.add_argument("--preserve", type=Path, metavar="ROOT", help="capture all non-ignored untracked files here")
    parser.add_argument("output", type=Path, help="new private directory outside the source checkouts")
    parser.add_argument("paths", nargs="*", help="tested file paths relative to the Git root")
    args = parser.parse_args()
    if not args.paths and (args.root or not args.preserve):
        parser.error("supply tested paths or use --preserve ROOT alone")
    if GIT_OVERRIDES.intersection(os.environ):
        parser.error("run without Git repository or index overrides")

    try:
        output = args.output.parent.resolve(strict=True) / args.output.name
        jobs = {}
        if args.paths:
            jobs["tested.json"] = (args.root or Path.cwd(), args.paths)
        if args.preserve:
            jobs["kept.json"] = (args.preserve, None)
        if len(jobs) == 2:
            with ThreadPoolExecutor(max_workers=2) as pool:
                reads = {key: pool.submit(capture, *job, output) for key, job in jobs.items()}
                maps = {key: read.result() for key, read in reads.items()}
            if maps["tested.json"].keys() & maps["kept.json"].keys():
                raise Mismatch("a tested path would replace an untracked file")
        else:
            maps = {key: capture(*job, output) for key, job in jobs.items()}
        save(output, maps)
    except Mismatch as error:
        parser.error(str(error))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        parser.error("could not capture files; check Git roots, paths and new output directory")
    print(" ".join(f"{name}={len(data)}" for name, data in maps.items()))


if __name__ == "__main__":
    main()
