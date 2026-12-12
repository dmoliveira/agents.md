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
    def test_consumer_resolves_shared_files_and_detects_broken_links(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            instructions = project / "AGENTS.md"
            instructions.symlink_to(ROOT / "AGENTS.md")
            skills = project / ".agents"
            skills.symlink_to(ROOT / ".agents", target_is_directory=True)
            self.assertEqual(check_repository(project), ([], 2))
            skills.unlink()
            skills.symlink_to(project / "missing")
            self.assertTrue(check_repository(project)[0])
            instructions.unlink()
            instructions.symlink_to(project / "missing")
            self.assertTrue(check_repository(project)[0])

    def test_repository_skill_layout_passes(self) -> None:
        errors, skill_count = check_repository(ROOT)
        self.assertEqual(errors, [])
        self.assertEqual(skill_count, 2)

    def test_always_on_prompt_is_small_and_names_one_execution_surface(self) -> None:
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(instructions.splitlines()), 15)
        self.assertIn("one text execution tool", instructions)
        self.assertIn("view_media", instructions)
        self.assertIn(".agents/skills/<name>/SKILL.md", instructions)
        self.assertNotIn("Codememory", instructions)
        self.assertNotIn("execution lanes", instructions)

    def test_execution_contract_uses_markdown_state_and_async_logs(self) -> None:
        contract = (ROOT / "docs/execution-contract.md").read_text(encoding="utf-8")
        for required in (
            "timeout",
            "async=true",
            "absolute local log path",
            "ordinary Markdown",
            "recursively through Bash",
        ):
            self.assertIn(required, contract)
        self.assertNotIn("Codememory", contract)

    def test_adapter_limits_extra_tool_to_media(self) -> None:
        adapter = (ROOT / "docs/agent-tool-adapters.md").read_text(encoding="utf-8")
        self.assertIn("one text execution surface", adapter)
        self.assertIn("Do not register separate file", adapter)
        self.assertIn("Add `view_media` only", adapter)

    def test_efficiency_evaluation_tracks_required_metrics(self) -> None:
        evaluation = (ROOT / "docs/efficiency-evaluation.md").read_text(
            encoding="utf-8"
        )
        for metric in (
            "accuracy",
            "tokens",
            "turns",
            "dollar cost",
            "prompt-cache hit rate",
        ):
            self.assertIn(metric, evaluation)
        self.assertTrue((ROOT / "scripts/evaluate_efficiency.py").is_file())

    def test_obsolete_tracker_and_orchestration_guides_are_removed(self) -> None:
        for path in (
            "docs/codememory-workflow.md",
            "docs/codememory-conventions.md",
            "docs/orchestration-advanced.md",
            "docs/operations-loop-runbook.md",
            ".codememory/config.yaml",
        ):
            self.assertFalse((ROOT / path).exists(), path)

    def test_concise_mode_preserves_semantics(self) -> None:
        skill = (ROOT / ".agents/skills/concise-mode/SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Preserve negation", skill)
        self.assertIn("`off` remains authoritative", skill)


if __name__ == "__main__":
    unittest.main()
