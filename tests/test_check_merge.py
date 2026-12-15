import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

from scripts import capture_digests, check_merge


def run_git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-pager", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
         "-c", "core.hooksPath=/dev/null", *args],
        cwd=repo, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10,
    ).decode().strip()


class MergeCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                                         GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0"))
        cls.seed = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        git = partial(run_git, cls.seed)
        git("init", "--template=", "-b", "main")
        git("commit", "--allow-empty", "-m", "base")
        git("switch", "-c", "topic")
        cls.name = "tested λ\nfile"
        (cls.seed / cls.name).write_bytes(b"tested\n")
        git("add", "--", cls.name)
        git("commit", "-m", "topic")
        git("switch", "main")
        git("merge", "--no-ff", "-m", "merge", "topic")
        git("remote", "add", "origin", str(cls.seed / "offline"))
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        git("branch", "--set-upstream-to=origin/main")
        cls.merge, cls.base, cls.head = git("rev-parse", "HEAD", "HEAD^1", "HEAD^2").splitlines()

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = shutil.copytree(self.seed, root / "activated checkout")
        self.git = partial(run_git, self.repo)
        self.path = self.repo / self.name
        self.snapshot = {"number": 42, "state": "OPEN", "baseRefName": "main", "baseRefOid": self.base,
                         "headRefOid": self.head, "changedFiles": 1, "files": [{"path": self.name}]}
        self.pr, self.hashes, self.keep = (root / name for name in ("before.json", "digests.json", "kept.json"))
        self.pr.write_text(json.dumps(self.snapshot))
        self.hashes.write_text(json.dumps({self.path.name: hashlib.sha256(self.path.read_bytes()).hexdigest()}))

    def verify(self, **kwargs):
        return check_merge.check(self.repo, self.pr, self.merge, **kwargs)

    def capture(self, *args, **env):
        return subprocess.run(
            [sys.executable, "-B", capture_digests.__file__, *args], cwd=self.repo,
            env=dict(os.environ, **env), stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=15, check=False,
        )

    def test_capture_before_merge_then_verify_both_private_maps(self):
        topic = self.repo.parent / "tested checkout"
        self.git("worktree", "add", "--detach", str(topic), self.head)
        self.git("switch", "-C", "main", self.base)
        draft = self.repo / "private draft\nλ"
        draft.write_bytes(b"preserve")
        (self.repo / ".git/info").mkdir(exist_ok=True)
        (self.repo / ".git/info/exclude").write_text("ignored\n")
        (self.repo / "ignored").touch()
        proof = self.repo.parent / "new maps"
        result = self.capture("--root", topic, "--preserve", self.repo, proof, "--", self.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "tested.json=1 kept.json=1\n")
        tested, kept = proof / "tested.json", proof / "kept.json"
        self.assertEqual(json.loads(tested.read_bytes()), json.loads(self.hashes.read_bytes()))
        self.assertEqual(json.loads(kept.read_bytes()), {draft.name: hashlib.sha256(draft.read_bytes()).hexdigest()})
        for item in (proof, tested, kept):
            self.assertEqual(item.stat().st_mode & 0o077, 0)
        self.git("switch", "-C", "main", self.merge)
        self.assertIn("digests=1 preserved=1", self.verify(digests=tested, preserve=kept))

    def test_capture_preserve_only_and_literal_unstaged_names(self):
        dest = self.repo.parent / "proof"
        empty = self.capture("--preserve", self.repo, dest)
        self.assertEqual(empty.stdout, "kept.json=0\n")
        self.assertEqual(json.loads((dest / "kept.json").read_bytes()), {})
        self.assertFalse((dest / "tested.json").exists())
        files = {"-draft": b"one", "[abc]": b"two", "a": b"three"}
        for name, body in files.items():
            (self.repo / name).write_bytes(body)
        output = self.repo.parent / "other"
        tested = self.capture(output, "--", "-draft", "[abc]")
        self.assertEqual(tested.stdout, "tested.json=2\n")
        self.assertEqual(set(json.loads((output / "tested.json").read_bytes())), {"-draft", "[abc]"})
        self.assertFalse((output / "kept.json").exists())
        self.assertNotEqual(self.capture("--preserve", self.repo, dest).returncode, 0)
        self.assertEqual(json.loads((dest / "kept.json").read_bytes()), {})

    def test_capture_rejects_unsafe_or_incomplete_batches_without_publishing(self):
        output = self.repo.parent / "proof"
        link = self.repo / "private-link"
        link.symlink_to(self.path)
        for args in (
            (output, self.name, "missing-private"), (output, link.name), (output, self.name, self.name),
            (output, "../before.json"), (output, ".git/HEAD"), (output, "*"),
            ("--preserve", self.repo, output, self.name),
        ):
            result = self.capture(*args)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertNotRegex(result.stderr, "private|Traceback|λ")
            self.assertFalse(output.exists())
        link.unlink()
        link.touch()
        conflict = self.capture("--preserve", self.repo, output, link.name)
        self.assertIn("would replace", conflict.stderr)
        self.assertFalse(output.exists())
        inside = self.repo / "new"
        self.assertNotEqual(self.capture(inside, self.name).returncode, 0)
        self.assertFalse(inside.exists())
        self.assertNotEqual(self.capture(output, self.name, GIT_INDEX_FILE="private").returncode, 0)
        self.assertFalse(output.exists())

    def test_capture_failed_second_write_removes_only_new_evidence(self):
        output = self.repo.parent / "proof"
        write = json.dump

        def fail_second(data, stream, **kwargs):
            write(data, stream, **kwargs)
            if not data:
                raise OSError("disk full")

        with patch.object(json, "dump", fail_second), self.assertRaises(OSError):
            capture_digests.save(output, {"tested.json": {"one": "digest"}, "kept.json": {}})
        self.assertFalse(output.exists())
        self.assertTrue(self.pr.exists())

    def test_active_merge_and_exact_untracked_bytes_offline(self):
        other = self.repo / "untracked\nnote"
        other.write_bytes(b"preserve")
        self.keep.write_text(json.dumps({other.name: hashlib.sha256(other.read_bytes()).hexdigest()}))
        with self.assertRaisesRegex(check_merge.Mismatch, "untracked"):
            self.verify()
        result = self.verify(digests=self.hashes, preserve=self.keep)
        self.assertEqual(result, f"PR #42 branch=main merge={self.merge} parents=match tree=head "
                                 "upstream=match paths=1 digests=1 preserved=1")
        other.write_bytes(b"replaced")
        with self.assertRaisesRegex(check_merge.Mismatch, "digest differs"):
            self.verify(preserve=self.keep)
        other.unlink()
        with self.assertRaisesRegex(check_merge.Mismatch, "missing untracked"):
            self.verify(preserve=self.keep)

    def test_staged_reversal_wrong_branch_and_stale_upstream_fail_even_at_expected_head(self):
        self.path.write_bytes(b"staged\n")
        self.git("add", "--", self.path.name)
        self.path.write_bytes(b"tested\n")
        with self.assertRaisesRegex(check_merge.Mismatch, "tracked changes"):
            self.verify()
        self.git("restore", "--staged", "--", self.path.name)
        self.git("switch", "--track", "-c", "other", "origin/main")
        with self.assertRaisesRegex(check_merge.Mismatch, "base branch"):
            self.verify()
        self.git("switch", "main")
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        with self.assertRaisesRegex(check_merge.Mismatch, "upstream"):
            self.verify()

    def test_tested_bytes_checked_even_if_git_assumes_path_is_unchanged(self):
        self.git("update-index", "--assume-unchanged", "--", self.path.name)
        self.path.write_bytes(b"edited\n")
        self.assertFalse(self.git("status", "--porcelain", "--", "."))
        with self.assertRaisesRegex(check_merge.Mismatch, "digest differs at --digests"):
            self.verify(digests=self.hashes)

    def test_rejects_clipped_reordered_or_unrelated_pr_evidence(self):
        for changed in (
            {"state": "MERGED"}, {"changedFiles": 2}, {"files": [{"path": "other"}]},
            {"files": self.snapshot["files"] * 2, "changedFiles": 2},
            {"baseRefOid": self.head, "headRefOid": self.base}, {"headRefOid": "topic"},
        ):
            self.pr.write_text(json.dumps(self.snapshot | changed))
            with self.subTest(changed=changed), self.assertRaises(check_merge.Mismatch):
                self.verify()

    def test_extra_parent_or_different_tree_fails_even_with_replacement_refs(self):
        for tree, extra, message in (("topic", ["-p", self.merge], "parents"), (self.base, [], "tree")):
            oid = self.git("commit-tree", tree + "^{tree}", "-p", self.base, "-p", self.head, *extra, "-m", "other")
            self.git("switch", "-C", "main", oid)
            self.git("update-ref", "refs/remotes/origin/main", oid)
            self.git("replace", "-f", oid, self.merge)
            with self.subTest(tree=tree), self.assertRaisesRegex(check_merge.Mismatch, message):
                check_merge.check(self.repo, self.pr, oid)

    def test_cli_rejects_invalid_digests_without_echoing_input(self):
        key = json.dumps(self.path.name)
        for text in ('{"../private": "hidden"}', '{"private":', f'{{{key}:"hidden",{key}:"private"}}',
                     json.dumps({self.path.name: "0" * 64})):
            self.hashes.write_text(text)
            result = subprocess.run(
                [sys.executable, "-B", check_merge.__file__, self.repo, self.pr, self.merge, "--digests", self.hashes],
                stdin=subprocess.DEVNULL, timeout=15, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertNotRegex(result.stderr, "private|hidden|Traceback|tested")

    def test_linked_preserved_path_and_inherited_index_are_not_trusted(self):
        link = self.repo / "link"
        link.symlink_to(self.path)
        self.keep.write_text(json.dumps({link.name: hashlib.sha256(link.read_bytes()).hexdigest()}))
        with self.assertRaisesRegex(check_merge.Mismatch, "invalid file"):
            self.verify(preserve=self.keep)
        with (patch.dict(os.environ, GIT_INDEX_FILE=str(self.repo / ".git/index")),
              self.assertRaisesRegex(check_merge.Mismatch, "overrides")):
            self.verify()
