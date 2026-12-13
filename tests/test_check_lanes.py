import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_lanes import check


class LanesTest(unittest.TestCase):
    def test_separate_worktrees_and_hidden_reversals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            parent, a, b = (root / name for name in ("parent", "first", "second"))
            parent.mkdir()

            def git(where, *argv):
                subprocess.run(
                    ["git", "--no-pager", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                     "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *argv],
                    cwd=where, env=dict(os.environ, GIT_EDITOR="true", GIT_TERMINAL_PROMPT="0"),
                    check=True, timeout=8, capture_output=True,
                )

            git(parent, "init", "-b", "main")
            git(parent, "commit", "--allow-empty", "-m", "fixture")
            for path in (a, b):
                git(parent, "worktree", "add", "-b", path.name, str(path))
            lanes = [[str(a), "src"], [str(b), "tests"]]
            base = check(parent, lanes, ["docs"], None).split()[0].split("=")[1]
            # Stage a file and remove it from disk: using the parent's index
            # for both trees would make this out-of-scope change disappear.
            (a / "wrong").write_text("not owned")
            git(a, "add", "--", "wrong")
            (a / "wrong").unlink()
            with self.assertRaisesRegex(ValueError, "out-of-scope"):
                check(parent, lanes, [], base)
            with (patch.dict(os.environ, GIT_INDEX_FILE=str(parent / ".git/index")),
                  self.assertRaisesRegex(ValueError, "index overrides")):
                check(parent, lanes, [], base)
            git(a, "restore", "--staged", "--", "wrong")
            # A second checkout of one branch isn't independent, even if both
            # roots are clean. Both fixture refs still point at the same SHA.
            git(b, "symbolic-ref", "HEAD", "refs/heads/first")
            with self.assertRaisesRegex(ValueError, "distinct task branch"):
                check(parent, lanes, [], None)
            git(b, "symbolic-ref", "HEAD", "refs/heads/second")
            for bad in ("src/also", "SRC", "../other", "docs/guide"):
                with self.assertRaises(ValueError):
                    check(parent, [lanes[0], [str(b), bad]], ["docs"], None)
            with self.assertRaises(ValueError):
                check(parent, [[str(parent), "lib"]], [], None)
            (a / "src").mkdir()
            (a / "src/file").write_text("allowed")
            self.assertIn("changed=1,0", check(parent, lanes, [], base))
            with self.assertRaises(ValueError):
                check(parent, lanes, [], None)
            (b / "wrong").write_text("outside")
            git(b, "add", "--", "wrong")
            git(b, "commit", "-m", "unexpected")
            git(b, "rm", "--", "wrong")
            with self.assertRaisesRegex(ValueError, "out-of-scope"):
                check(parent, lanes, [], base)
