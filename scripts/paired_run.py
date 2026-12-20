#!/usr/bin/env python3
"""Run one check on selected tracked working files via SSH or a local rehearsal."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from check_lanes import GIT_OVERRIDES, claim, git, identity

WORKER = Path(__file__).resolve().with_name("paired_worker.py")
MAX_BYTES = 128 * 1024 * 1024
PRIVATE = re.compile(
    r"\.env.*|.*\.env|\.git|\.ssh|\.aws|\.gnupg|\.codememory|\.netrc|\.npmrc|\.pypirc|"
    r"id_(?:rsa|dsa|ecdsa|ed25519).*|(?:credentials?|secrets?|auth)(?:\..*)?|"
    r".*\.(?:key|pem|p12|pfx|jks|kdbx|sqlite3?|db)",
    re.I,
)


def snapshot(paths: list[str], stream) -> dict:
    if not paths or GIT_OVERRIDES.intersection(os.environ):
        raise ValueError("name tracked paths and remove Git repository/index overrides")
    root = Path.cwd()
    identity(root)
    selected = [claim(p) for p in paths]
    entries = git(root, "--literal-pathspecs", "ls-files", "--stage", "-z",
                  "--error-unmatch", "--", *map(str, selected))
    names, size = [], 0
    with zipfile.ZipFile(stream, "w") as archive:
        for entry in entries.rstrip(b"\0").split(b"\0"):
            meta, raw = entry.split(b"\t", 1)
            mode, _, stage = meta.split()
            name = raw.decode()
            path = root / name
            if (stage != b"0" or mode not in (b"100644", b"100755")
                    or not name.isprintable() or "\\" in name
                    or any(PRIVATE.fullmatch(p) for p in Path(name).parts)
                    or not path.is_relative_to(root) or path.resolve(strict=True) != path):
                raise ValueError(f"refusing linked, conflicted, private or unsafe entry {len(names) + 1}")
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
                info = os.fstat(src.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError("only regular files with one link are supported")
                size += info.st_size
                if size > MAX_BYTES or len(names) >= 4096:
                    raise ValueError("select fewer files (limit: 4096 files, 128 MiB)")
                # Omit timestamps and ownership so the same inputs have a stable receipt.
                member = zipfile.ZipInfo(name)
                member.compress_type = zipfile.ZIP_DEFLATED
                member.external_attr = (info.st_mode & 0o777) << 16
                with archive.open(member, "w") as dest:
                    remaining = info.st_size
                    while remaining:
                        block = src.read(min(remaining, 1024 * 1024))
                        if not block:
                            raise ValueError("file shrank during packing")
                        dest.write(block)
                        remaining -= len(block)
                if os.fstat(src.fileno()).st_mtime_ns != info.st_mtime_ns or src.read(1):
                    raise ValueError("file changed during packing")
            names.append(name)
    packed = stream.tell()
    stream.seek(0)
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    stream.seek(0)
    return dict(files=len(names), bytes=size, packed=packed, sha256=digest.hexdigest(), paths=names)


def transport(args) -> list[str]:
    source = WORKER.read_text(encoding="utf-8")
    if args.local:
        return [sys.executable, "-I", "-B", "-c", source]
    host = args.host or os.getenv("PAIRED_HOST", "")
    if not re.fullmatch(r"(?:[\w.][\w.-]*@)?[a-zA-Z0-9][\w.-]*", host, re.ASCII):
        raise ValueError("specify --host [user@]alias or set PAIRED_HOST")
    # Only the fixed bootstrap is shell text. Send all job data and argv on stdin.
    bootstrap = ('export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:'
                 '$HOME/.cargo/bin:$HOME/.bun/bin:/usr/bin:/bin:/usr/sbin:/sbin"\n'
                 'exec python3 -I -B -c ' + shlex.quote(source))
    return ["ssh", "-T", "-a", "-x", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
            "-oClearAllForwardings=yes", "-oConnectTimeout=6", "-oServerAliveInterval=10",
            "-oServerAliveCountMax=2", *(["-S", "~/.ssh/paired-%C"] if args.reuse else []),
            host, bootstrap]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     usage="%(prog)s [options] PATH ... -- COMMAND [ARG ...]")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--host", help="trusted SSH alias or user@host (default: PAIRED_HOST)")
    target.add_argument("--local", action="store_true", help="run the same worker locally")
    target.add_argument("--plan", action="store_true", help="list inputs and receipt offline")
    parser.add_argument("--probe", action="store_true", help="check capacity and named tools instead of paths")
    parser.add_argument("--reuse", action="store_true", help="use the ~/.ssh/paired-%%C control path")
    parser.add_argument("--seconds", type=int, default=600, help="worker time limit (default: 600)")
    parser.add_argument("--expect", help="require this exact SHA-256 from --plan before sending")
    parser.add_argument("paths", nargs="*")
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    args, command = parser.parse_args(argv[:split]), argv[split + 1:]
    if args.reuse and (args.local or args.plan):
        parser.error("--reuse needs an SSH target")
    if args.probe or args.plan:
        if split < len(argv) or args.expect is not None or (args.probe and args.plan):
            parser.error("use --probe [TOOL ...] or --plan PATH ... alone")
    elif not command or not 1 <= args.seconds <= 86400:
        parser.error("provide PATH ... -- COMMAND [ARG ...] and a 1–86400 second limit")

    start = time.monotonic()
    try:
        with tempfile.TemporaryFile() as payload:
            if args.probe:
                if any(not re.fullmatch(r"[\w.+-]+", name) for name in args.paths):
                    raise ValueError("supply tool names, not paths")
                payload.write(json.dumps({"probe": args.paths}).encode() + b"\n")
            else:
                with tempfile.TemporaryFile() as bundle:
                    receipt = snapshot(args.paths, bundle)
                    if args.plan:
                        print(json.dumps(receipt, indent=2))
                        return 0
                    if args.expect is not None and receipt["sha256"] != args.expect:
                        raise ValueError("snapshot changed; review a new --plan")
                    del receipt["paths"]
                    print("paired:", json.dumps(receipt), file=sys.stderr, flush=True)
                    job = dict(command=command, seconds=args.seconds, sha256=receipt["sha256"])
                    payload.write(json.dumps(job).encode() + b"\n")
                    shutil.copyfileobj(bundle, payload)
            payload.seek(0)
            result = subprocess.run(transport(args), stdin=payload,
                                    timeout=30 if args.probe else args.seconds + 60)
            print(f"paired: exit={result.returncode} wall={time.monotonic() - start:.3f}s", file=sys.stderr)
            return result.returncode if result.returncode >= 0 else 128 - result.returncode
    except subprocess.TimeoutExpired:
        print("paired: transport or setup timeout; check the peer before retrying", file=sys.stderr)
        return 124
    except (OSError, ValueError, subprocess.CalledProcessError, RuntimeError) as error:
        print(f"paired: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
