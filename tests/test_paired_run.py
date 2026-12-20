from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts/paired_run.py"


class PairedRunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.env = dict(os.environ, PAIRED_HOST="", PRIVATE_TOKEN="local-only",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        (self.root / "src").mkdir()
        self.file = self.root / "src/input file"
        self.file.write_text("index")
        self.git("add", "--", "src")
        self.file.write_text("working copy")

    def git(self, *args):
        subprocess.run(["git", "--no-pager", *args], check=True, cwd=self.root, env=self.env, timeout=10)

    def invoke(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", RUNNER, *args], cwd=self.root, env=self.env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_plan_pins_current_bytes_and_excludes_untracked_files(self):
        (self.root / "src/local").write_text("private")
        plan = json.loads(self.invoke("--plan", "src").stdout)
        self.assertEqual(plan["paths"], ["src/input file"])
        self.assertEqual(plan["bytes"], len("working copy"))
        command = ("--local", "--expect", plan["sha256"], "src", "--", "cat", "src/input file")
        self.assertEqual(self.invoke(*command).stdout, "working copy")
        self.file.write_text("updated copy")
        self.assertIn("snapshot changed", self.invoke(*command, code=2).stderr)

    def test_process_isolation_literal_args_executable_mode_and_failure(self):
        script = self.root / "run"
        script.write_text(
            '#!/bin/sh\nprintf "%s\\n" "$PWD" "$1" "${PRIVATE_TOKEN-absent}"\n'
            'echo changed > "src/input file"\necho diagnostic >&2\nexit 17\n'
        )
        script.chmod(0o700)
        self.git("add", "--", "run")
        arg = "one 'quoted' $HOME; $(exit 31)"
        result = self.invoke("--local", "run", "src", "--", "./run", arg, code=17)
        cwd, value, token = result.stdout.splitlines()
        self.assertEqual((value, token), (arg, "absent"))
        self.assertIn("diagnostic", result.stderr)
        self.assertFalse(Path(cwd).exists())
        self.assertEqual(self.file.read_text(), "working copy")

    def test_refuse_private_files_links_and_broad_or_missing_inputs(self):
        for name in (".env.test", "key.pem", ".codememory/data", "secrets.json"):
            target = self.root / name
            target.parent.mkdir(exist_ok=True)
            target.write_text("contents")
            self.git("add", "--", name)
            self.invoke("--plan", name, code=2)
        for name in (".", "../src", "src/*", "missing", "/etc/passwd"):
            self.invoke("--plan", name, code=2)
        self.file.unlink()
        self.file.symlink_to("../key.pem")
        self.invoke("--plan", "src", code=2)
        self.file.unlink()
        (self.root / "src").rename(self.root / "old")
        (self.root / "src").symlink_to("old")
        (self.root / "old/input file").touch()
        self.invoke("--plan", "src", code=2)

    def test_probe_and_timeout(self):
        result = self.invoke("--local", "--probe", "git", "missing-tool-987654321", code=1)
        tools = json.loads(result.stdout)["tools"]
        self.assertTrue(tools["git"])
        self.assertIsNone(tools["missing-tool-987654321"])
        result = self.invoke("--local", "--seconds", "1", "src", "--", "sleep", "30", code=124)
        self.assertIn("time limit", result.stderr)

    def test_ssh_gets_only_static_bootstrap_and_never_retries_locally(self):
        ssh = self.root / "ssh"
        ssh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > args\nexit 255\n')
        ssh.chmod(0o700)
        self.env["PATH"] = f"{self.root}:{self.env['PATH']}"
        job = ("src", "--", "touch", "job-marker")
        self.invoke(*job, code=2)
        self.invoke("--host=-V", *job, code=2)
        self.invoke("--host", "peer", "--expect", "stale", *job, code=2)
        self.assertFalse((self.root / "args").exists())
        self.invoke("--host", "peer", *job, code=255)
        options = (self.root / "args").read_text()
        self.assertIn("StrictHostKeyChecking=yes", options)
        self.assertIn("BatchMode=yes", options)
        self.assertNotIn("job-marker", options)
        self.assertFalse((self.root / "job-marker").exists())
