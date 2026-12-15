import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import checkout_summary
from scripts.check_lanes import check, snapshot


def git(where, *argv, check=True):
    return subprocess.run(
        ["git", "--no-pager", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *argv],
        cwd=where, env=dict(os.environ, GIT_EDITOR="true", GIT_TERMINAL_PROMPT="0"),
        check=check, timeout=8, capture_output=True,
    )


class CheckoutSummaryTest(unittest.TestCase):
    def setUp(self):
        # User includes and URL rewrites must not change which fixtures can share a query.
        self.enterContext(patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1"))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.parent = self.root / "parent"
        self.parent.mkdir()
        git(self.parent, "init", "-b", "main", "--template=")
        (self.parent / "tracked").write_text("base\n")
        git(self.parent, "add", "--", "tracked")
        git(self.parent, "commit", "-m", "base")

    def report(self, *paths, **env):
        script = Path(__file__).resolve().parents[1] / "scripts/checkout_summary.py"
        return subprocess.run([sys.executable, "-B", script, *paths], cwd=self.root, capture_output=True, check=False,
                              timeout=15, stdin=subprocess.DEVNULL, env=dict(os.environ, **env), text=True)

    def clone(self):
        worker = self.root / "fresh checkout"
        git(self.root, "clone", "--quiet", "--no-local", "--template=", "--", str(self.parent), str(worker))
        return worker

    def queries(self, *roots):
        trace = self.root / "git-trace"
        trace.unlink(missing_ok=True)
        result = self.report("--remote", "origin", *roots, GIT_TRACE2_EVENT=str(trace))
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [event["argv"] for event in map(json.loads, trace.read_bytes().splitlines())
                 if event["event"] == "start" and "ls-remote" in event["argv"]]
        return result.stdout.splitlines(), [argv[argv.index("origin") + 1:] for argv in calls]

    def test_linked_checkouts_share_one_listing_with_unique_exact_refs_in_input_order(self):
        git(self.parent, "branch", "stable", "HEAD")
        git(self.parent, "branch", "nested/refs/heads/stable", "HEAD")
        worker = self.clone()
        second, third = (self.root / name for name in ("release", "again"))
        git(worker, "worktree", "add", "--track", "-b", "release", str(second), "origin/stable")
        git(worker, "worktree", "add", "--track", "-b", "again", str(third), "origin/main")
        git(third, "commit", "--allow-empty", "-m", "ahead")
        git(self.parent, "branch", "-d", "stable")
        git(self.parent, "commit", "--allow-empty", "-m", "new main")
        tip = git(self.parent, "rev-parse", "HEAD").stdout.decode().strip()
        rows, queries = self.queries(second, worker, self.parent, third)
        self.assertEqual(queries, [["refs/heads/stable", "refs/heads/main"]])
        self.assertTrue(rows[0].endswith("remote=unlisted"))
        self.assertTrue(rows[1].endswith(f"+0 -0 clean tracking=stale live={tip}"))
        self.assertTrue(rows[2].endswith("remote=skipped"))
        self.assertTrue(rows[3].endswith(f"+1 -0 clean tracking=stale live={tip}"))

    def test_distinct_clones_and_worktree_overrides_keep_their_own_listing(self):
        worker = self.clone()
        second, separate = (self.root / name for name in ("second", "separate"))
        git(worker, "worktree", "add", "--track", "-b", "second", str(second), "origin/main")
        git(self.root, "clone", "-q", "--no-local", "--template=", "--", str(self.parent), str(separate))
        rows, queries = self.queries(worker, separate, second)
        self.assertEqual(queries, [["refs/heads/main"]] * 2)
        self.assertTrue(all(row.endswith("tracking=current") for row in rows))
        git(worker, "config", "extensions.worktreeConfig", "true")
        git(separate, "commit", "--allow-empty", "-m", "elsewhere")
        git(second, "config", "--worktree", "url." + str(separate) + ".insteadOf", str(self.parent))
        rows, queries = self.queries(worker, second)
        self.assertEqual(queries, [["refs/heads/main"]] * 2)
        self.assertTrue(rows[0].endswith("tracking=current"))
        tip = git(separate, "rev-parse", "HEAD").stdout.decode().strip()
        self.assertTrue(rows[1].endswith(f"tracking=stale live={tip}"))

    def test_relative_remote_names_can_refer_to_different_repos_per_worktree(self):
        worker = self.clone()
        second = self.root / "other"
        git(worker, "worktree", "add", "--track", "-b", "also", str(second), "origin/main")
        for root in (worker, second):
            git(root, "clone", "-q", "--no-local", "--template=", "--", str(self.parent), "git@local")
        git(second / "git@local", "commit", "--allow-empty", "-m", "different")
        git(worker, "remote", "set-url", "origin", "git@local")
        rows, queries = self.queries(second, worker)
        self.assertEqual(queries, [["refs/heads/main"]] * 2)
        self.assertIn("tracking=stale", rows[0])
        self.assertIn("tracking=current", rows[1])

    def test_conditional_include_cannot_hide_a_failed_query_behind_a_sibling(self):
        worker = self.clone()
        second = self.root / "second"
        git(worker, "worktree", "add", "--track", "-b", "next", str(second), "origin/main")
        rules = self.root / "next.config"
        missing = self.root / "private-missing-server"
        git(worker, "config", "--file", str(rules), f"url.{missing}.insteadOf", str(self.parent))
        git(worker, "config", "includeIf.onbranch:next.path", str(rules))
        failed = self.report("--remote", "origin", worker, second)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stdout, "")
        self.assertIn("checkout 2: could not read remote", failed.stderr)
        self.assertNotIn("private-missing-server", failed.stderr)

    def test_remote_checks_the_tracking_tip_not_head_and_never_fetches(self):
        worker = self.clone()
        git(worker, "branch", "-m", "topic")
        git(worker, "commit", "--allow-empty", "-m", "local")
        current = self.report("--remote", "origin", worker)
        self.assertIn(" vs origin/main +1 -0 clean tracking=current\n", current.stdout)
        git(self.parent, "commit", "--allow-empty", "-m", "new remote tip")
        remote = git(self.parent, "rev-parse", "HEAD").stdout.decode().strip()
        git(worker, "worktree", "add", "--track", "-b", "second", str(self.root / "second"), "origin/main")
        before = git(worker, "show-ref").stdout
        rows = self.report("--remote", "origin", self.root / "second", worker, self.parent)
        self.assertEqual(rows.returncode, 0, rows.stderr)
        first, second, last = rows.stdout.splitlines()
        self.assertTrue(first.endswith(f" vs origin/main +0 -0 clean tracking=stale live={remote}"))
        self.assertTrue(second.endswith(f" vs origin/main +1 -0 clean tracking=stale live={remote}"))
        self.assertTrue(last.endswith(" no-upstream clean remote=skipped"))
        self.assertEqual(git(worker, "show-ref").stdout, before)
        self.assertNotEqual(git(worker, "cat-file", "-e", remote, check=False).returncode, 0)

    def test_remote_resolves_custom_fetch_mapping_and_rejects_ref_tail_matches(self):
        worker = self.clone()
        git(worker, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/mirror/*")
        git(worker, "update-ref", "refs/remotes/mirror/main", "HEAD")
        git(worker, "branch", "mirror/main", "HEAD")  # Git disambiguates the display name.
        head = git(worker, "rev-parse", "HEAD").stdout.decode().strip()
        self.assertIn(" +0 -0 clean target=origin/main tracking=current", self.report("--remote", "origin", worker).stdout)
        git(worker, "update-ref", "-d", "refs/remotes/mirror/main")
        self.assertIn(f" ? clean target=origin/main tracking=unknown live={head}",
                      self.report("--remote", "origin", worker).stdout)
        git(self.parent, "branch", "-m", "nested/refs/heads/main")
        self.assertIn(" ? clean target=origin/main remote=unlisted", self.report("--remote", "origin", worker).stdout)

    def test_only_the_requested_remote_is_contacted_and_errors_do_not_publish_partial_rows(self):
        worker = self.clone()
        git(worker, "remote", "set-url", "origin", str(self.root / "private-missing-server"))
        offline = self.report(worker)
        self.assertTrue(offline.stdout.endswith(" vs origin/main +0 -0 clean\n"))
        self.assertEqual(self.report("--remote", "other", worker).stdout,
                         offline.stdout.rstrip() + " remote=skipped\n")
        for flag, value, error in (("--remote", "origin", "checkout 2: could not read remote"),
                                   ("--remote", "../server", "remote name"), ("--rem", "origin", "unrecognized")):
            result = self.report(flag, value, self.parent, worker)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn(error, result.stderr)
            self.assertNotIn("private-missing-server", result.stderr)

    def test_remote_requires_one_exact_object_id_and_a_consistent_branch(self):
        ref = b"refs/heads/main"
        sha = b"a" * 64
        row = sha + b"\t" + ref + b"\n"
        with patch.object(checkout_summary, "git", return_value=row):
            self.assertEqual(checkout_summary.advertised(self.parent, "origin", [ref]), {ref: sha})
        for bad in (row + row, row[1:], row.replace(b"a" * 64, b"0" * 40), b"diagnostic"):
            with patch.object(checkout_summary, "git", return_value=bad), self.assertRaises(ValueError):
                checkout_summary.advertised(self.parent, "origin", [ref])
        fields = b"*\t" + sha + b"\torigin/main\torigin\trefs/heads/main\trefs/remotes/origin/main\n"
        headers = {b"head": b"main", b"oid": sha, b"upstream": b"origin/main", b"ab": b"+0 -0"}
        for changed in (fields.replace(b"*", b" "), fields.replace(sha, b"b" * 64), fields.replace(b"main", b"new")):
            with (patch.object(checkout_summary, "git", return_value=changed) as probe,
                  self.assertRaisesRegex(ValueError, "changed")):
                checkout_summary.tracking_ref(self.parent, headers, "origin")
            probe.assert_called_once()

    def test_handoff_keeps_checkout_order_and_counts_each_change_layer_without_filenames(self):
        worker = self.root / "other checkout"
        git(self.parent, "worktree", "add", "--track", "-b", "topic", str(worker), "main")
        git(worker, "commit", "--allow-empty", "-m", "ahead")
        git(self.parent, "commit", "--allow-empty", "-m", "behind")
        (worker / "tracked").write_text("index\n")
        git(worker, "add", "--", "tracked")
        (worker / "tracked").write_text("base\n")
        (worker / "private\n# branch.head injected").touch()
        (worker / "new folder").mkdir()
        (worker / "new folder/untracked").touch()
        result = self.report(worker, self.parent)
        self.assertEqual(result.returncode, 0, result.stderr)
        heads = [git(root, "rev-parse", "HEAD").stdout.decode().strip() for root in (worker, self.parent)]
        self.assertEqual(result.stdout.splitlines(), [
            f"1: topic {heads[0]} vs main +1 -1 staged=1 unstaged=1 untracked=2",
            f"2: main {heads[1]} no-upstream clean",
        ])

    def test_missing_tracking_ref_detached_unborn_and_conflicted_states(self):
        git(self.parent, "switch", "--track", "-c", "feature", "main")
        git(self.parent, "branch", "-d", "main")
        self.assertIn(" vs main ? clean", self.report(self.parent).stdout)
        git(self.parent, "switch", "--detach")
        self.assertIn("1: (detached) ", self.report(self.parent).stdout)
        (self.parent / "tracked").write_text("left\n")
        git(self.parent, "commit", "-am", "left")
        left = git(self.parent, "rev-parse", "HEAD").stdout.decode().strip()
        git(self.parent, "switch", "feature")
        (self.parent / "tracked").write_text("right\n")
        git(self.parent, "commit", "-am", "right")
        self.assertEqual(git(self.parent, "merge", "--no-edit", left, check=False).returncode, 1)
        other = self.root / "initial"
        git(self.root, "init", "-b", "main", "--template=", str(other))
        result = self.report(self.parent, other)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(" vs main ? conflicts=1\n2: main (initial) no-upstream clean", result.stdout)

    def test_no_partial_report_for_an_invalid_root_or_inherited_index(self):
        subdir = self.parent / "subdirectory"
        subdir.mkdir()
        for result, error in (
            (self.report(self.parent, subdir), "checkout 2"),
            (self.report(self.parent, GIT_INDEX_FILE=str(self.root / "index")), "overrides"),
        ):
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn(error, result.stderr)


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
