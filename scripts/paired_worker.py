"""Self-contained POSIX worker sent by paired_run.py. No remote installation."""

import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import suppress
from pathlib import Path


def probe(names):
    if sys.platform == "darwin":
        memory = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=5))
    else:
        memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    tools = {name: shutil.which(name) for name in names}
    print(json.dumps(dict(os=platform.system(), arch=platform.machine(), python=platform.python_version(),
                          cpus=os.cpu_count(), load1=os.getloadavg()[0], ram_gib=round(memory / 2**30, 1),
                          free_disk_gib=round(shutil.disk_usage(tempfile.gettempdir()).free / 2**30, 1),
                          tools=tools)))
    return int(None in tools.values())


def unpack(stream, expected, work):
    with tempfile.TemporaryFile() as bundle:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            bundle.write(block)
        if digest.hexdigest() != expected:
            raise ValueError("incomplete snapshot")
        with zipfile.ZipFile(bundle) as archive:
            for entry in archive.infolist():
                path = Path(entry.filename)
                if path.is_absolute() or ".." in path.parts or entry.is_dir():
                    raise ValueError("unsafe snapshot path")
                target = work / path
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                if (entry.external_attr >> 16) & 0o111:
                    target.chmod(0o700)


def interrupted(signum, frame):
    raise SystemExit(128 + signum)


def main():
    os.umask(0o077)
    signal.signal(signal.SIGHUP, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    stream = sys.stdin.buffer
    job = json.loads(stream.readline())
    if "probe" in job:
        return probe(job["probe"])
    with tempfile.TemporaryDirectory(prefix="paired-") as root:
        work, home = Path(root) / "work", Path(root) / "home"
        work.mkdir()
        home.mkdir()
        unpack(stream, job["sha256"], work)
        env = dict(PATH=os.environ["PATH"], HOME=str(home), TMPDIR=root,
                   GIT_TERMINAL_PROMPT="0", GIT_EDITOR="true")
        start = time.monotonic()
        proc = subprocess.Popen(job["command"], cwd=work, env=env, stdin=subprocess.DEVNULL,
                                start_new_session=True)
        try:
            status = proc.wait(timeout=job["seconds"])
        except subprocess.TimeoutExpired:
            print("paired: worker time limit reached", file=sys.stderr)
            return 124
        finally:
            # A check may have started helpers. They must not outlive its workspace.
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            print(f"paired: compute={time.monotonic() - start:.3f}s", file=sys.stderr)
        return status if status >= 0 else 128 - status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"paired: worker: {error}", file=sys.stderr)
        sys.exit(2)
