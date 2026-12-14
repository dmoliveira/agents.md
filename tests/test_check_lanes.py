import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_lanes import check, snapshot


def git(where, *argv, check=True):
    return subprocess.run(
        ["git", "--no-pager", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *argv],
        cwd=where, env=dict(os.environ, GIT_EDITOR="true", GIT_TERMINAL_PROMPT="0"),
        check=check, timeout=8, capture_output=True,
    )


class LanesTest(unittest.TestCase):
    def test_eight_writers_checked_together(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            parent = root / "parent"
            parent.mkdir()
            git(parent, "init", "-b", "main")
            git(parent, "commit", "--allow-empty", "-m", "fixture")
            lanes = []
            for number in range(1, 9):
                worker = root / f"worker-{number}"
                git(parent, "worktree", "add", "-b", worker.name, str(worker))
                lanes.append([str(worker), f"area-{number}"])
            base = git(parent, "rev-parse", "HEAD").stdout.decode().strip()
            check(parent, lanes, ["docs"], None)
            with self.assertRaisesRegex(ValueError, "--tips requires --verify"):
                check(parent, lanes, ["docs"], None, tips=True)
            with self.assertRaisesRegex(ValueError, "overlapping"):
                check(parent, lanes[:-1] + [[lanes[-1][0], "area-1/nested"]], ["docs"], None)
            with self.assertRaisesRegex(ValueError, "1 to 8"):
                check(parent, lanes + [[str(root / "ninth"), "area-9"]], [], None)
            for directory, owned in lanes:
                (Path(directory) / owned).touch()
            self.assertIn("changed=1,1,1,1,1,1,1,1", check(parent, lanes, ["docs"], base))
            self.assertEqual(check(parent, lanes, ["docs"], base, tips=True).splitlines()[1:],
                             [f"lane={i} head={base} committed=0 pending=1" for i in range(1, 9)])
            (Path(lanes[-1][0]) / "area-1").touch()
            with self.assertRaisesRegex(ValueError, "worker 8: .*out-of-scope"):
                check(parent, lanes, ["docs"], base)

    def test_committed_and_pending_changes_stay_in_lane_order_on_multiple_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            parent = root / "parent"
            parent.mkdir()
            git(parent, "init", "-b", "main")
            git(parent, "commit", "--allow-empty", "-m", "base")
            base = git(parent, "rev-parse", "HEAD").stdout.decode().strip()
            lanes = []
            for number in range(1, 5):
                worker = root / f"worker {number}"
                git(parent, "worktree", "add", "-b", f"lane-{number}", str(worker))
                owned = f"area-{number}"
                lanes.append([str(worker), owned])
                (worker / owned).mkdir()
                (worker / owned / "tracked").touch()
                git(worker, "add", "--", owned)
                git(worker, "commit", "-m", "owned")
                for i in range(number - 1):
                    (worker / owned / f"pending {i}").touch()
            self.assertEqual(check(parent, lanes, [], base), f"base={base} changed=1,2,3,4")
            self.assertEqual(check(parent, lanes[::-1], [], base), f"base={base} changed=4,3,2,1")
            heads = [git(Path(folder), "rev-parse", "HEAD").stdout.decode().strip() for folder, _ in lanes]
            # Both layers touch tracked. Its staged reversal must not hide the commit.
            git(Path(lanes[1][0]), "rm", "--", "area-2/tracked")
            rows = check(parent, lanes[::-1], [], base, tips=True).splitlines()
            self.assertEqual(rows, [
                f"base={base} changed=4,3,2,1",
                f"lane=1 head={heads[3]} committed=1 pending=3",
                f"lane=2 head={heads[2]} committed=1 pending=2",
                f"lane=3 head={heads[1]} committed=1 pending=2",
                f"lane=4 head={heads[0]} committed=1 pending=0",
            ])
            self.assertEqual(check(parent, lanes[1:2], [], base, tips=True).splitlines(),
                             [f"base={base} changed=2", f"lane=1 head={heads[1]} committed=1 pending=2"])
            git(Path(lanes[1][0]), "restore", "--staged", "--worktree", "--", "area-2/tracked")
            # An out-of-scope commit hidden by a staged deletion must still
            # win over a later, faster failure on a missing directory.
            worker = Path(lanes[1][0])
            (worker / "foreign").touch()
            git(worker, "add", "--", "foreign")
            git(worker, "commit", "-m", "outside")
            git(worker, "rm", "--", "foreign")
            lanes[3][0] = str(root / "missing")
            with self.assertRaisesRegex(ValueError, "worker 2: 1 out-of-scope"):
                check(parent, lanes, [], base, tips=True)
            with self.assertRaises(FileNotFoundError):
                check(parent, lanes[::-1], [], base)

    def test_snapshot_preserves_literal_paths_and_rejects_unmerged_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            git(repo, "init", "-b", "main")
            with self.assertRaisesRegex(ValueError, "existing commit"):
                snapshot(repo)
            (repo / "old").write_text("base\n")
            git(repo, "add", "--", "old")
            git(repo, "commit", "-m", "base")
            git(repo, "switch", "-c", "topic")
            (repo / "old").write_text("topic\n")
            git(repo, "commit", "-am", "topic")
            git(repo, "switch", "main")
            (repo / "old").write_text("main\n")
            git(repo, "commit", "-am", "main")
            self.assertNotEqual(git(repo, "merge", "topic", check=False).returncode, 0)
            (repo / "old").write_text("resolved but not staged\n")
            with self.assertRaisesRegex(ValueError, "unmerged"):
                snapshot(repo)
            git(repo, "merge", "--abort")
            git(repo, "mv", "--", "old", "  new\nname")
            (repo / "x y").write_text("not tracked")
            _, branch, paths = snapshot(repo)
            self.assertEqual(branch, b"main")
            self.assertEqual(paths, {Path("old"), Path("  new\nname"), Path("x y")})

    def test_separate_worktrees_and_hidden_reversals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            parent, a, b = (root / name for name in ("parent", "first", "second"))
            parent.mkdir()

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
            git(a, "add", "--", "src/file")
            git(a, "commit", "-m", "allowed")
            (a / "src/file").write_text("edited again")
            (a / "src/new").touch()
            self.assertIn("changed=2,0", check(parent, lanes, [], base))
            (parent / "src").touch()
            with self.assertRaisesRegex(ValueError, "overlapping"):
                check(parent, lanes, [], base)
            (parent / "src").unlink()
            (b / "wrong").write_text("outside")
            git(b, "add", "--", "wrong")
            git(b, "commit", "-m", "unexpected")
            git(b, "rm", "--", "wrong")
            with self.assertRaisesRegex(ValueError, "out-of-scope"):
                check(parent, lanes, [], base)
