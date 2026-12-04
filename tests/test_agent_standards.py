from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_agent_standards import check_repository, validate_skill


def make_skill(directory: Path, frontmatter: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        f"---\n{frontmatter}\n---\n\nInstructions.\n", encoding="utf-8"
    )
    return directory


class SkillMetadataTests(unittest.TestCase):
    def test_accepts_standard_and_folded_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = make_skill(
                Path(temporary) / "sample-skill",
                "name: sample-skill\ndescription: >\n  Handles a sample workflow.\n  Use for sample tasks.",
            )
            self.assertEqual(validate_skill(skill_dir), [])

    def test_accepts_optional_nested_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = make_skill(
                Path(temporary) / "sample-skill",
                'name: sample-skill\ndescription: Sample workflow.\nmetadata:\n  author: team\n  version: "1"',
            )
            self.assertEqual(validate_skill(skill_dir), [])

    def test_rejects_missing_name(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = make_skill(
                Path(temporary) / "sample", "description: A sample workflow."
            )
            self.assertTrue(
                any(
                    "missing required name" in error
                    for error in validate_skill(skill_dir)
                )
            )

    def test_rejects_missing_description(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = make_skill(Path(temporary) / "sample", "name: sample")
            self.assertTrue(
                any("description" in error for error in validate_skill(skill_dir))
            )

    def test_rejects_invalid_name_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = make_skill(
                Path(temporary) / "bad--name", "name: bad--name\ndescription: Sample."
            )
            self.assertTrue(
                any("lowercase letters" in error for error in validate_skill(skill_dir))
            )

    def test_rejects_name_directory_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = make_skill(
                Path(temporary) / "sample-folder",
                "name: sample-name\ndescription: Sample.",
            )
            self.assertTrue(
                any(
                    "must match directory" in error
                    for error in validate_skill(skill_dir)
                )
            )

    def test_rejects_overlong_name(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            name = "a" * 65
            skill_dir = make_skill(
                Path(temporary) / name, f"name: {name}\ndescription: Sample."
            )
            self.assertTrue(
                any("name exceeds 64" in error for error in validate_skill(skill_dir))
            )

    def test_rejects_empty_description(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = make_skill(
                Path(temporary) / "sample", "name: sample\ndescription: ''"
            )
            self.assertTrue(
                any("missing or empty" in error for error in validate_skill(skill_dir))
            )

    def test_rejects_non_string_description_values(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            for value in ("true", "null", "42", "[sample]", "{key: value}"):
                with self.subTest(value=value):
                    skill_dir = make_skill(
                        Path(temporary) / "sample",
                        f"name: sample\ndescription: {value}",
                    )
                    self.assertTrue(
                        any(
                            "expected a string" in error
                            for error in validate_skill(skill_dir)
                        )
                    )

    def test_rejects_overlong_description(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            description = "x" * 1025
            skill_dir = make_skill(
                Path(temporary) / "sample", f"name: sample\ndescription: {description}"
            )
            self.assertTrue(
                any(
                    "description exceeds 1024" in error
                    for error in validate_skill(skill_dir)
                )
            )

    def test_rejects_missing_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            skill_dir = Path(temporary) / "sample"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text("# No metadata\n", encoding="utf-8")
            self.assertTrue(
                any(
                    "must start with YAML frontmatter" in error
                    for error in validate_skill(skill_dir)
                )
            )


class RepositoryContractTests(unittest.TestCase):
    def test_repository_skill_layout_passes(self) -> None:
        errors, skill_count = check_repository(ROOT)
        self.assertEqual(errors, [])
        self.assertEqual(skill_count, 2)

    def test_iterative_testing_mode_gate_remains_explicit(self) -> None:
        skill = (ROOT / ".agents/skills/iterative-testing/SKILL.md").read_text(
            encoding="utf-8"
        )
        for mode in ("`off` disables", "`auto` applies", "`on` applies"):
            self.assertIn(mode, skill)

    def test_iterative_testing_defaults_to_auto(self) -> None:
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Iterative testing defaults to `auto`", instructions)

    def test_lane_selection_uses_full_request(self) -> None:
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Classify the full request before the first mutation", instructions)
        self.assertIn("Use the highest lane it already needs", instructions)
        self.assertIn("review-only requests", instructions)
        self.assertIn("review-plus-ship request", instructions)
        self.assertNotIn("Start in the narrowest lane", instructions)

    def test_merge_requires_green_checks_and_blocker_free_review(self) -> None:
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(
            "merge when required checks pass and the latest review has no blocker",
            instructions,
        )

    def test_missing_codememory_blocks_remote_delivery(self) -> None:
        workflow = (ROOT / "docs/codememory-workflow.md").read_text(encoding="utf-8")
        self.assertIn("When the Codememory CLI is missing", workflow)
        self.assertIn("do not push, open/update a PR, merge, delete state", workflow)
        self.assertIn("**large-depth or high-risk** work", workflow)

    def test_legacy_tracking_tools_are_excluded(self) -> None:
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Never use `br` or Agent Mail", instructions)

    def test_concise_mode_explicit_off_remains_authoritative(self) -> None:
        skill = (ROOT / ".agents/skills/concise-mode/SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("explicit `off` remains authoritative", skill)

    def test_concise_default_preserves_meaning(self) -> None:
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        workflow = (ROOT / "docs/concise-communication-workflow.md").read_text(
            encoding="utf-8"
        )
        skill = (ROOT / ".agents/skills/concise-mode/SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Concise mode defaults to `full`", instructions)
        self.assertIn("defaults to `full` in `AGENTS.md`", workflow)
        self.assertIn("Preserve negation", skill)
        self.assertIn("never drop words mechanically", skill)

    def test_next_tasks_require_verified_readiness(self) -> None:
        workflow = (ROOT / "docs/codememory-workflow.md").read_text(encoding="utf-8")
        self.assertIn("Recommend only tasks marked ready", workflow)
        self.assertIn("`top_task` can have `ready: false`", workflow)
        self.assertIn("If Codememory is unavailable", workflow)


if __name__ == "__main__":
    unittest.main()
