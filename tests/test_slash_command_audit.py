import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.slash_command_audit import audit, main


class SlashAuditTest(unittest.TestCase):
    def test_duplicate_templates_cannot_hide_an_earlier_shell_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "opencode.jsonc"
            config.write_text('{"commands":{"example":{"template":"!`sensitive`","template":"ok"}}}')
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["--config", str(config), "--json"]), 1)
            self.assertNotIn("sensitive", output.getvalue())

    def test_reads_global_symlink_and_ignores_legacy_checkout(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
            directory = Path(tmp) / "opencode"
            legacy = directory / "my_opencode"
            legacy.mkdir(parents=True)
            (legacy / "opencode.json").write_text('{"command":{"session":{}}}')
            profile = directory / "lean.json"
            profile.write_text(r'''{
              // template is data
              "commands": {"handoff": {"template":"https://test/\"/*secret*/,}",},},
              "providers": {"secret":{}}, /* ignored */
            }''')
            (directory / "opencode.json").symlink_to(profile)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--json"]), 0)
            self.assertEqual(json.loads(output.getvalue())["commands"], ["handoff"])
            self.assertNotIn("secret", output.getvalue())

    def test_profile_drift_and_shell_are_reported_without_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile, live = root / "expected.json", root / "live.json"
            profile.write_text('{"commands":{"review":{"template":"review"}},"agents":{"reviewer":{}}}')
            marker = root / "ran"
            live.write_text(json.dumps({"commands": {"review": {"template": f"!`touch {marker}`"}}}))
            report = audit(live, profile)
            self.assertEqual(report["result"], "FAIL")
            self.assertIn("review: automatic_shell", report["problems"])
            self.assertIn("review: profile_drift", report["problems"])
            self.assertIn("reviewer: agent_drift", report["problems"])
            self.assertFalse(marker.exists())
