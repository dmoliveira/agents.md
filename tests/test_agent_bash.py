from __future__ import annotations

import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.agent_bash import main, run_bash


class AgentBashTests(unittest.TestCase):
    def test_unavailable_process_notifications_fall_back_to_waitpid(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(os, "pidfd_open", create=True, side_effect=PermissionError),
        ):
            result = run_bash("printf fallback; exit 9", log_dir=Path(tmp))
            self.assertEqual((result.output, result.return_code), ("fallback", 9))
            self.assertFalse(result.backgrounded)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_large_failure_keeps_private_full_log_and_bounded_head_tail(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = run_bash("printf 'start-middle-end'; exit 3",
                              log_dir=Path(temporary), max_bytes=10)
            self.assertEqual(result.return_code, 3)
            self.assertEqual(result.output, "start\n…\ne-end")
            self.assertEqual(result.log_file.read_text(), "start-middle-end")
            self.assertEqual(result.log_file.stat().st_mode & 0o077, 0)

    def test_separate_arguments_stay_literal_and_nonfinite_wait_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            literal = "a b $(printf changed)"
            self.assertEqual(main(["--log-dir", tmp, "--", "printf", "%s", literal]), 0)
            self.assertEqual(out.getvalue(), literal)
            with self.assertRaises(ValueError):
                run_bash("true", timeout_seconds=float("nan"), log_dir=Path(tmp))

    def test_completed_command_returns_combined_output_and_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = run_bash(
                "printf out; printf err >&2; exit 7",
                timeout_seconds=2,
                log_dir=Path(temporary),
            )

        self.assertFalse(result.backgrounded)
        self.assertEqual(result.return_code, 7)
        self.assertEqual(result.output, "outerr")
        self.assertIsNone(result.log_file)

    def test_timeout_detaches_and_keeps_writing_to_log(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = run_bash(
                "sleep 0.1; printf complete",
                timeout_seconds=0.01,
                log_dir=Path(temporary),
            )

            self.assertTrue(result.backgrounded)
            self.assertIsNotNone(result.process_id)
            self.assertTrue(result.log_file.is_file())

            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if result.log_file.read_text(encoding="utf-8") == "complete":
                    break
                time.sleep(0.02)

            self.assertEqual(result.log_file.read_text(encoding="utf-8"), "complete")
            os.waitpid(result.process_id, 0)

    def test_async_mode_detaches_immediately(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = run_bash(
                "sleep 0.1; printf async",
                async_mode=True,
                log_dir=Path(temporary),
            )
            self.assertTrue(result.backgrounded)
            self.assertIsNotNone(result.process_id)
            self.assertEqual(result.output, "")

            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if result.log_file.read_text(encoding="utf-8") == "async":
                    break
                time.sleep(0.02)

            self.assertEqual(result.log_file.read_text(encoding="utf-8"), "async")
            os.waitpid(result.process_id, 0)


if __name__ == "__main__":
    unittest.main()
