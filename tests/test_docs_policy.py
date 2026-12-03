from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def generation_commands(text: str) -> list[str]:
    commands = []
    in_bash = False
    pending = ""
    for line in text.splitlines():
        if line.startswith("```"):
            in_bash = line == "```bash"
            pending = ""
            continue
        if not in_bash or line.lstrip().startswith("#"):
            continue
        pending += line.rstrip().removesuffix("\\") + " "
        if line.rstrip().endswith("\\"):
            continue
        if "codex-image generate" in pending:
            commands.append(pending)
        pending = ""
    return commands


class DocsPolicyTests(unittest.TestCase):
    def test_image_examples_explicitly_select_api(self) -> None:
        text = (ROOT / "docs/codex-image-cli.md").read_text(encoding="utf-8")
        commands = generation_commands(text)
        self.assertGreaterEqual(len(commands), 2)
        for command in commands:
            self.assertIn("--provider api", command)
        self.assertTrue(any("--dry-run" in command for command in commands))

    def test_single_line_generation_is_checked(self) -> None:
        commands = generation_commands(
            "```bash\ncodex-image generate --prompt test\n```"
        )
        self.assertEqual(len(commands), 1)
        self.assertNotIn("--provider api", commands[0])


if __name__ == "__main__":
    unittest.main()
