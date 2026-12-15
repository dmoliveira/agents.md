from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.agent_bash import main, run_bash


class AgentBashTests(unittest.TestCase):
    def test_crowded_checks_retain_the_nested_log_build_errors_and_subtest_index(self) -> None:
        import re

        class Inventory(unittest.TestCase):
            def test_profiles(self):
                for name in ("mail", "docs", "nav", "build", "sync", "links", "app"):
                    with self.subTest(profile=name):
                        self.assertSetEqual({f"new-{name}"}, {f"old-{name}"})

        stream = io.StringIO()
        unittest.TextTestRunner(stream=stream, verbosity=2).run(Inventory("test_profiles"))
        path = "Partial failure; full log: /tmp/équipe A/check.log"
        build = "src/setup.c:71: error: missing header"
        cleanup = "error: cleanup failed"
        noise = "".join(f"warning: deprecated name {i}\n" for i in range(80))
        data = (noise + build + "\n" + path + "\n" + stream.getvalue() + cleanup + "\naudit ... FAIL\n").encode()
        with tempfile.TemporaryDirectory() as tmp, patch("scripts.agent_bash._spawn") as spawn:
            log = Path(tmp) / "build.log"
            log.write_bytes(data)

            def replay(budget, *args):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(["--from-log", str(log), "--max-bytes", str(budget), *args]), 0)
                self.assertLessEqual(len(out.getvalue().encode()), budget)
                return out.getvalue()

            compact = replay(1200, "--view", "checks")
            page = replay(400, "--view", "checks")
            for text in (compact, page):
                self.assertTrue(text.startswith(path + "\n"))
                self.assertEqual(text.count(path), 1)
                self.assertIn(build, text)
                self.assertIn(cleanup, text)
                self.assertIn("FAILED (failures=7)", text)
            self.assertIn("#4 FAIL: test_profiles (profile='build')", compact)
            self.assertIn("first only:\n'new-build'\nsecond only:\n'old-build'", compact)
            self.assertIn("audit ... FAIL", compact)
            self.assertNotIn("Inventory.test_profiles)", compact)
            ids = re.findall(r"(?m)^#(\d+) FAIL:", page)
            cursor = re.search(r"\[more: --failure-start (\d+)\]$", page)
            self.assertIsNotNone(cursor)
            rest = replay(1200, "--failure-start", cursor[1])
            self.assertEqual(ids + re.findall(r"(?m)^#(\d+) FAIL:", rest), list("1234567"))
            detail = replay(1200, "--failure", "4")
            self.assertIn("(profile='build')", detail)
            self.assertNotIn(cleanup, detail)
            self.assertEqual(log.read_bytes(), data)
            spawn.assert_not_called()

    def test_nested_paths_are_complete_deduplicated_and_never_followed(self) -> None:
        from scripts.output_views import format_view

        path = "Preview (checks); full output: /missing/folder with spaces/failure.log"
        noise = "".join(f"error: item {i}\n" for i in range(40))
        data = (noise + path + "\n" + path + "\n1 failed\n").encode()
        with patch.object(Path, "open", side_effect=AssertionError("must not open a path from output")):
            text = format_view(data, "checks", 300, fields=[])
            self.assertEqual(text.count(path), 1)
            self.assertTrue(text.startswith(path))
            self.assertIn("1 failed", text)
            long = data.replace(path.encode(), b"Partial failure; full log: /" + b"wide" * 1000)
            bounded = format_view(long, "checks", 240, fields=[])
            self.assertIn("path omitted", bounded)
            self.assertNotIn("wide", bounded)
            self.assertLessEqual(len(bounded.encode()), 240)
            self.assertIn("1 failed", bounded)
            self.assertEqual(format_view(data, "checks", 120, fields=[], previous=data),
                             "0 new; 0 absent vs prior log\n1 failed")

    def test_checks_keep_different_primary_exceptions_when_full_paths_and_fixture_output_overflow(self) -> None:
        from scripts.output_views import format_view

        class Sample(unittest.TestCase):
            def test_a(self):
                raise ValueError("invalid cursor")

            def test_b(self):
                self.fail("stale revision")

        stream = io.StringIO()
        stream.write("".join(f"error: probe rejected sample {n}\n" for n in range(30)))
        unittest.TextTestRunner(stream=stream).run(unittest.TestSuite([Sample("test_a"), Sample("test_b")]))
        # Ensure this exceeds the budget even under short CI checkout paths.
        data = stream.getvalue().replace('File "', 'File "/long/' + "deep/" * 40).encode()
        text = format_view(data, "checks", 320, fields=[])
        self.assertLessEqual(len(text.encode()), 320)
        self.assertIn("ValueError: invalid cursor | .../test_agent_bash.py:", text)
        self.assertIn("AssertionError: stale revision | .../test_agent_bash.py:", text)
        self.assertIn("FAILED (failures=1, errors=1)", text)

    def test_mixed_checks_do_not_advertise_an_unavailable_page_for_a_cut_off_suite(self) -> None:
        from scripts.output_views import format_view

        header = "Partial failure; full log: /tmp/full.log\n"
        failure = "=" * 70 + "\nFAIL: test_a\n" + "-" * 70 + "\nAssertionError: " + "z" * 500 + "\n"
        footer = "-" * 70 + "\nRan 8 tests in 0.001s\n\nFAILED (failures=8)\n"
        data = (header + failure * 2 + footer + "error: failed to clean\n").encode()
        preview = format_view(data, "checks", 360, fields=[])
        self.assertTrue(preview.startswith(header))
        self.assertIn("error: failed to clean", preview)
        self.assertIn("FAILED (failures=8)", preview)
        self.assertNotIn("--failure-start", preview)

    def test_unittest_index_pages_complete_labels_and_advances_past_a_wide_subtest(self) -> None:
        import re

        class Lots(unittest.TestCase):
            def test_item(self):
                for i in range(16):
                    with self.subTest(key="界" * 300 if i == 5 else i):
                        self.fail(f"item {i}")

        log = io.StringIO()
        unittest.TextTestRunner(stream=log).run(Lots("test_item"))
        data = log.getvalue().encode()
        with tempfile.TemporaryDirectory() as tmp, patch("scripts.agent_bash._spawn") as spawn:
            saved = Path(tmp) / "suite.log"
            saved.write_bytes(data)
            args = ["--from-log", str(saved), "--max-bytes", "190"]
            seen = []
            cursor = []
            while True:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main([*args, "--view", "unittest", *cursor]), 0)
                page = out.getvalue()
                self.assertLessEqual(len(page.encode()), 190)
                self.assertIn("FAILED (failures=16)", page)
                labels = [line for line in page.splitlines() if line.startswith("#")]
                self.assertTrue(labels)
                seen.extend(labels)
                more = re.search(r"\[more: --failure-start (\d+)\]$", page)
                if not more:
                    break
                self.assertEqual(int(more[1]), len(seen) + 1)
                self.assertLess(len(seen), 16)
                cursor = ["--failure-start", more[1]]
            self.assertEqual(len(seen), 16)
            for n, title in enumerate(seen, 1):
                if n == 6:
                    self.assertTrue(title.startswith("#6 FAIL: test_item") and title.endswith("..."))
                else:
                    self.assertEqual(title, f"#{n} FAIL: test_item (key={n - 1})")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main([*args, "--failure", "11"]), 0)
            self.assertIn("item 10", out.getvalue())
            self.assertEqual(saved.read_bytes(), data)
            spawn.assert_not_called()

    def test_failure_index_rejects_incomplete_logs_and_conflicting_selectors(self) -> None:
        from scripts.output_views import MAX_SCAN, format_failure

        complete = ("=" * 70 + "\nFAIL: test_bad\n" + "-" * 70 + "\nAssertionError: PRIVATE\n"
                    + "-" * 70 + "\nRan 1 test in 0.001s\n\nFAILED (failures=1)\n").encode()
        for data, start in ((complete, 0), (complete, 2), (complete[:-12], 1), (complete + b"x" * MAX_SCAN, 1)):
            with self.assertRaises(ValueError) as caught:
                format_failure(data, start, 200, index=True)
            self.assertNotIn("PRIVATE", str(caught.exception))
        with contextlib.redirect_stderr(io.StringIO()):
            for extra in (["--failure", "1"], ["--match-file", "1"], ["--max-bytes", "127"],
                          ["--view", "checks"], ["--", "false"]):
                with self.assertRaises(SystemExit):
                    main(["--from-log", "suite.log", "--failure-start", "2", *extra])

    def test_tight_unittest_view_keeps_middle_subtests_and_both_set_directions(self) -> None:
        from scripts.output_views import format_failure, format_view

        class Inventory(unittest.TestCase):
            def test_items(self):
                for row in range(1, 8):
                    with self.subTest(row=row):
                        self.assertSetEqual({f"only-{row}"}, {f"other-{row}"})

        log = io.StringIO()
        unittest.TextTestRunner(stream=log).run(Inventory("test_items"))
        data = log.getvalue().encode()
        full = format_view(data, "unittest", len(data), fields=[])
        self.assertEqual(full.count("Items in the first set"), 7)
        self.assertEqual(full.count("test_agent_bash.py:"), 7)
        compact = format_view(data, "unittest", 1200, fields=[])
        self.assertEqual(compact.count("test_agent_bash.py:"), 1)
        self.assertLessEqual(len(compact.encode()), 1200)
        index = format_view(data, "unittest", 350, fields=[])
        self.assertLessEqual(len(index.encode()), 350)
        for i in range(1, 8):
            title = f"#{i} FAIL: test_items (row={i})"
            self.assertIn(title, index)
            self.assertIn(f"{title}\nAssertionError: first only:\n'only-{i}'\nsecond only:\n'other-{i}'", compact)
        self.assertIn("FAILED (failures=7)", index)
        self.assertIn("--failure N", index)
        detail = format_failure(data, 4, 1200)
        self.assertIn("(row=4)", detail)
        self.assertIn("'other-4'", detail)
        self.assertNotIn("'other-5'", detail)

    def test_unittest_index_keeps_short_causes_and_does_not_invent_a_shared_location(self) -> None:
        from scripts.output_views import format_view

        class Mixed(unittest.TestCase):
            def test_first(self):
                raise ValueError("missing cursor")

            def test_long(self):
                self.fail("界" * 3000)

            def test_last(self):
                self.fail("invalid page")

        log = io.StringIO()
        runner = unittest.TextTestRunner(stream=log)
        runner.run(Mixed("test_first"))
        runner.run(unittest.TestSuite([Mixed("test_long"), Mixed("test_last")]))
        raw = log.getvalue().encode()
        preview = format_view(raw, "unittest", 820, fields=[])
        self.assertLessEqual(len(preview.encode()), 820)
        self.assertNotIn("Shared location", preview)
        self.assertIn("#1 ERROR: test_first\nValueError: missing cursor", preview)
        self.assertIn("FAILED (errors=1)", preview)
        self.assertIn("#2 FAIL: test_long", preview)
        self.assertIn("#3 FAIL: test_last\nAssertionError: invalid page", preview)
        self.assertIn("FAILED (failures=2)", preview)
        self.assertEqual(preview.count("test_agent_bash.py:"), 2)

    def test_unittest_view_selects_complete_reports_and_preserves_failure_numbers(self) -> None:
        class Cases(unittest.TestCase):
            def test_ok(self):
                print("error: negative probe")

            def test_rows(self):
                """Two rows need different fixes."""
                for name in ("east", "west"):
                    with self.subTest(name=name):
                        print("RuntimeError: captured fixture")
                        self.fail(f"wrong {name}")

            def test_reader(self):
                raise ValueError("reader stopped")

            @unittest.expectedFailure
            def test_recovered(self):
                pass

        log = io.StringIO()
        log.write("src/other.c:9: error: mixed build\n")
        with contextlib.redirect_stdout(log):
            unittest.TextTestRunner(stream=log).run(Cases("test_ok"))
            unittest.TextTestRunner(stream=log, buffer=True).run(
                unittest.TestSuite(Cases(name) for name in ("test_rows", "test_reader", "test_recovered"))
            )
            unittest.TextTestRunner(stream=log).run(Cases("test_reader"))
        log.write("cleanup: error: another check\n")
        data = log.getvalue().replace("\n", "\r\n").replace("FAIL:", "\033[31mFAIL:\033[0m").encode()
        with tempfile.TemporaryDirectory() as tmp, patch("scripts.agent_bash._spawn") as spawn:
            path = Path(tmp) / "mixed.log"
            path.write_bytes(data)

            def replay(*args):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(["--from-log", str(path), *args]), 0)
                return out.getvalue()

            broad = replay("--view", "checks")
            report = replay("--view", "unittest", "--max-bytes", "1200")
            for noise in ("mixed build", "negative probe", "captured fixture", "another check"):
                self.assertIn(noise, broad)
                self.assertNotIn(noise, report)
            self.assertIn("#2 FAIL: test_rows (name='east')", report)
            self.assertIn("#3 FAIL: test_rows (name='west')", report)
            self.assertIn("#4 ERROR: test_reader", report)
            self.assertIn("UNEXPECTED SUCCESS: test_recovered", report)
            self.assertIn("FAILED (failures=2, errors=1, unexpected successes=1)", report)
            self.assertIn("ValueError: reader stopped | ", report)
            self.assertIn("\nOK\n", report)
            self.assertEqual(report.count("\nRan "), 3)
            self.assertLessEqual(len(report.encode()), 1200)
            detail = replay("--failure", "3")
            self.assertIn("wrong west", detail)
            self.assertIn("captured fixture", detail)
            self.assertNotIn("wrong east", detail)
            self.assertEqual(path.read_bytes(), data)
            spawn.assert_not_called()

    def test_unittest_view_rejects_partial_inconsistent_and_oversized_reports_without_raw_output(self) -> None:
        block = "=" * 70 + "\nFAIL: test_broken\n" + "-" * 70 + "\nAssertionError: PRIVATE\n"
        footer = "-" * 70 + "\nRan 1 test in 0.001s\n\n"
        ok = footer + "OK\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.log"
            args = ["--from-log", str(path), "--view", "unittest"]
            for text in ("", "PRIVATE", ok + block, block + footer, block + ok, footer + "FAILED (errors=1)\n",
                         block + footer + "FAILED (errors=1)\n", ok + "PRIVATE" + "z" * (4 * 1024 * 1024)):
                path.write_text(text)
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(args), 0)
                self.assertIn("inspect the full log", out.getvalue())
                self.assertNotIn("PRIVATE", out.getvalue())
                self.assertNotIn("\nOK", out.getvalue())
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([*args, "--since-log", str(path)])

    def test_unittest_view_keeps_the_process_exit_status_and_full_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_report.py").write_text(
                "import unittest\n"
                "class Report(unittest.TestCase):\n"
                "    def test_one(self):\n"
                "        print('error: fixture', flush=True)\n"
                "        self.fail('é' * 300)\n"
            )
            runner = Path(__file__).resolve().parents[1] / "scripts/agent_bash.py"
            result = subprocess.run(
                [sys.executable, "-B", runner, "--log-dir", tmp, "--view", "unittest", "--max-bytes", "164",
                 "--", sys.executable, "-I", "-B", "-m", "unittest", "discover"],
                cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=8, check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("#1 FAIL: test_one", result.stdout.decode())
            self.assertIn(b"FAILED (failures=1)", result.stdout)
            self.assertNotIn(b"fixture", result.stdout)
            self.assertLessEqual(len(result.stdout), 164)
            saved, = root.glob("*.log")
            self.assertIn(b"error: fixture", saved.read_bytes())
            self.assertIn(str(saved.resolve()).encode(), result.stderr)

    def test_select_one_failure_across_real_unittest_reports_without_rerunning(self) -> None:
        class Broken(unittest.TestCase):
            def test_rows(self):
                """Check each row."""
                for row in ("first", "second"):
                    with self.subTest(row=row):
                        self.fail(f"incorrect {row} value")

            def test_reader(self):
                raise ValueError("reader stopped")

        log = io.StringIO()
        runner = unittest.TextTestRunner(stream=log)
        log.write("error: fixture noise " + "x" * 1400 + "\n")
        runner.run(Broken("test_rows"))
        runner.run(Broken("test_reader"))
        with tempfile.TemporaryDirectory() as tmp, patch("scripts.agent_bash._spawn") as spawn:
            saved = Path(tmp) / "failed.log"
            data = log.getvalue().replace("\n", "\r\n").encode()
            saved.write_bytes(data)
            args = ["--from-log", str(saved), "--max-bytes", "900"]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main([*args, "--view", "checks"]), 0)
            preview = out.getvalue()
            self.assertIn("#2 FAIL: test_rows", preview)
            self.assertIn("#3 ERROR: test_reader", preview)
            self.assertIn("ValueError: reader stopped", preview)
            self.assertLessEqual(len(preview.encode()), 900)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main([*args, "--failure", "2"]), 0)
            detail = out.getvalue()
            self.assertIn("#2/3 FAIL: test_rows", detail)
            self.assertIn("incorrect second value", detail)
            self.assertIn("Check each row.", detail)
            self.assertNotIn("incorrect first value", detail)
            self.assertNotIn("reader stopped", detail)
            self.assertNotIn("fixture noise", detail)
            self.assertEqual(saved.read_bytes(), data)
            self.assertEqual(list(saved.parent.iterdir()), [saved])
            spawn.assert_not_called()

    def test_failure_selection_fails_closed_and_obeys_byte_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            log = Path(tmp) / "log"
            args = ["--from-log", str(log), "--failure", "1"]
            for bad in (["--failure", "1", "--", "false"], [*args, "--failure", "0"],
                        [*args, "--view", "json"], [*args, "--since-log", str(log)], [*args, "--", "false"]):
                with self.assertRaises(SystemExit):
                    main(bad)
            partial = "=" * 70 + "\nFAIL: test_one\n" + "-" * 70 + "\n" + "é" * 200 + "\nAssertionError: end\n"
            full = partial + "-" * 70 + "\nRan 1 test in 0.001s\n\nFAILED (failures=1)\n"
            with contextlib.redirect_stdout(io.StringIO()) as out:
                for text in (partial, "PRIVATE\nFAIL: test_one\n", full + "x" * (4 * 1024 * 1024)):
                    log.write_text(text)
                    self.assertEqual(main(args), 2)
                log.write_text(full)
                self.assertEqual(main([*args, "--failure", "2"]), 2)
                self.assertEqual(out.getvalue(), "")
                self.assertEqual(main([*args, "--max-bytes", "96"]), 0)
            self.assertIn("#1/1 FAIL: test_one", out.getvalue())
            self.assertIn("AssertionError: end", out.getvalue())
            self.assertLessEqual(len(out.getvalue().encode()), 96)

    def test_check_details_survive_fixture_noise_and_compare_item_by_item(self) -> None:
        from scripts.output_views import format_view

        noise = "".join(f"error: expected failure in test fixture {i}\n" for i in range(200))
        check = "reachability: FAIL\n- unreachable script: scripts/orphan.py\n"
        assertion = (
            '  File "tests/test_make.py", line 72, in test_targets\n'
            "AssertionError: Items in the first set but not the second:\n'old'\n"
            "Items in the second set but not the first:\n'new'\n"
        )
        data = (noise + check + "other text\n- unrelated\n" + assertion + "\n'not an item'\n").encode()
        preview = format_view(data, "checks", 480, fields=[])
        self.assertIn("reachability: FAIL\n- unreachable script: scripts/orphan.py", preview)
        self.assertIn("tests/test_make.py:72", preview)
        self.assertIn("'new'", preview)
        full = format_view(data, "checks", len(data), fields=[])
        self.assertNotIn("unrelated", full)
        self.assertNotIn("not an item", full)
        newer = data.replace(b"'new'", b"'new'\n'lean-refresh'").replace(b"orphan.py", b"added.py")
        delta = format_view(newer, "checks", 200, fields=[], previous=data)
        self.assertIn("2 new; 1 absent", delta)
        self.assertIn("scripts/added.py", delta)
        self.assertIn("'lean-refresh'", delta)
        self.assertNotIn("'old'", delta)

    def test_checks_ignore_clock_changes_but_retain_timestamped_source_locations(self) -> None:
        from scripts.output_views import format_view

        setup = (
            b'"stale_cutoff_utc": "2026-12-14T18:22:05.814619+00:00",\n'
            b"2026-12-14 18:22:05 preparing build\n"
            b"[2026-12-14T18:22:05Z] ready\n"
            b"2026-12-14t18:22:05z: setup complete\n"
        )
        summary = b"Ran 2 tests in 0.25s\n\nOK\n"
        clean = format_view(setup + summary, "checks", 400, fields=[])
        self.assertEqual(clean, "0 distinct diagnostic lines\nRan 2 tests in 0.25s\nOK")
        changed = setup.replace(b"18:22:05", b"18:43:57")
        delta = format_view(changed + summary, "checks", 400, fields=[], previous=setup + summary)
        self.assertTrue(delta.startswith("0 new; 0 absent vs prior log\n"))

        details = (
            b"2026-12-14T18:43:57Z src/a.py:12:4: missing argument\n"
            b"2026-12-14T18:43:57Z warning: deprecated option\n"
            b"2026-12-14T18:43:57Z error: missing target\n"
            b"2026-12-14 18:43:57 error: unavailable\n"
            b"2026-12-14T18:43:57+00:00 failed to build\n"
            b"--> generated source\n"
            b"2026-12-14T18:43:57.py:9: invalid import\n"
            b"2026-12-14T18:43:57Z:7: invalid import\n"
        )
        delta = format_view(changed + details, "checks", 400, fields=[], previous=setup)
        self.assertEqual(delta.splitlines()[0], "8 new; 0 absent vs prior log")
        self.assertCountEqual(delta.splitlines()[1:], details.decode().splitlines())
        totals = b"2026-12-14 18:43:57 12 passed, 1 skipped"
        self.assertTrue(format_view(setup + totals, "checks", 400, fields=[]).endswith(totals.decode()))

    def test_replay_prioritizes_traceback_cause_and_compiler_error_over_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            log = directory / "validation.log"
            warnings = "".join(f"warning: check {i} failed\n" for i in range(400))
            traceback = (
                'Traceback (most recent call last):\n  File "test_decode.py", line 12, in test\n'
                '    decode(data)\n  File "codec.py", line 74, in decode\n'
                '    raise ValueError("bad tag")\nValueError: bad tag\n'
            )
            original = warnings + traceback + "src/decode.c:93: error: missing header\n" + warnings + "1 failed\n"
            log.write_text(original)
            args = ["--from-log", str(log), "--view", "checks", "--max-bytes", "240"]
            with contextlib.redirect_stdout(io.StringIO()) as out, patch("scripts.agent_bash._spawn") as spawn:
                self.assertEqual(main(args), 0)
                spawn.assert_not_called()
            text = out.getvalue()
            self.assertIn("ValueError: bad tag | codec.py:74", text)
            self.assertIn("src/decode.c:93: error: missing header", text)
            self.assertIn("1 failed", text)
            self.assertLessEqual(len(text.encode()), 240)
            self.assertEqual(list(directory.iterdir()), [log])
            self.assertEqual(log.read_text(), original)
            previous = directory / "old.log"
            previous.write_text(warnings * 2 + traceback)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main([*args, "--since-log", str(previous)]), 0)
            self.assertIn("1 new; 0 absent", out.getvalue())
            self.assertNotIn("bad tag", out.getvalue())

    def test_replay_never_runs_trailing_commands_or_dumps_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            log = Path(tmp) / "report.json"
            log.write_bytes(b"PRIVATE" + b"x" * (4 * 1024 * 1024))
            args = ["--from-log", str(log), "--view", "json"]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args), 0)
            self.assertIn("scan limit", out.getvalue())
            self.assertNotIn("PRIVATE", out.getvalue())
            for extra in (["--", "touch", str(log.parent / "unexpected")], ["--view", "auto"], ["--max-bytes", "0"]):
                with self.assertRaises(SystemExit):
                    main([*args, *extra])
            self.assertFalse((log.parent / "unexpected").exists())
            link = log.with_name("link")
            link.symlink_to(log)
            self.assertEqual(main(["--from-log", str(link)]), 2)

    def test_complete_successful_checks_omit_replay_path_but_keep_failed_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            receipt = "Running 1 command: unittest 2 files\nunittest: ran=3\ncheck-changed: PASS"
            args = ["--log-dir", tmp, "--view", "checks", "--max-bytes", "256", "--"]
            for ending in ("", "\n"):
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(main([*args, "printf", "%s", receipt + ending]), 0)
                self.assertEqual(out.getvalue(), receipt)
                self.assertEqual(err.getvalue(), "")
                self.assertEqual(list(Path(tmp).iterdir()), [])
            # A command can fail even when its last line claims success.
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main([*args, f"printf '%s\\n' '{receipt}'; exit 3"]), 3)
            log, = Path(tmp).glob("*.log")
            self.assertIn(str(log.resolve()), err.getvalue())
            self.assertEqual(log.read_text(), receipt + "\n")

    def test_changed_successful_checks_keep_original_bytes_for_replay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for data, budget in ((b"complete\r\n", 80), (b"\x1b[32mgreen\x1b[0m\n", 80),
                                 (b"bad\xff\n", 80), (b"complete\n", 8), (b"clipped content", 7),
                                 (b"setup noise\nRan 4 tests in 0.2s\n\nOK\n", 120)):
                with self.subTest(data=data):
                    payload = Path(tmp) / "original"
                    payload.write_bytes(data)
                    result = run_bash("cat original", cwd=Path(tmp), log_dir=Path(tmp),
                                      max_bytes=budget, view="checks")
                    self.assertEqual(result.return_code, 0)
                    self.assertLessEqual(len(result.output.encode()), budget)
                    self.assertEqual(result.log_file.read_bytes(), data)

    def test_filtered_cli_retains_failure_in_middle_and_original_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cli = [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "scripts/agent_bash.py"),
                   "--log-dir", tmp, "--view", "checks", "--max-bytes", "120"]
            source = "print('working\\n'*400);print('src/foo.py:9: error: bad');print('ok\\n'*500);exit(4)"
            result = subprocess.run([*cli, "--", sys.executable, "-c", source],
                                    capture_output=True, timeout=5, check=False)
            self.assertEqual(result.returncode, 4)
            self.assertIn(b"src/foo.py:9", result.stdout)
            self.assertLessEqual(len(result.stdout), 120)
            log, = Path(tmp).glob("*.log")
            self.assertIn(str(log.resolve()).encode(), result.stderr)
            self.assertEqual(log.read_bytes().count(b"working"), 400)
            self.assertFalse(log.stat().st_mode & 0o077)
            compared = subprocess.check_output(
                [*cli, "--since-log", str(log), "--", "printf",
                 "src/foo.py:9: error: bad\\nFAIL test_two\\n"], stderr=subprocess.PIPE, timeout=5)
            self.assertIn(b"FAIL test_two", compared)
            self.assertNotIn(b"src/foo.py", compared)

    def test_json_projection_never_falls_back_to_raw_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for payload in ('{"items":[{"name":"ok","private":"HIDE"}]}', 'HIDE invalid'):
                result = run_bash(f"printf '%s' '{payload}'", view="json", fields=["name"],
                                  max_bytes=100, log_dir=Path(tmp))
                self.assertNotIn("HIDE", result.output)
                self.assertIn("ok" if payload.startswith("{") else "Invalid", result.output)
                self.assertEqual(result.log_file.read_text(), payload)

    def test_replay_path_survives_a_client_keeping_only_the_start_of_combined_output(self) -> None:
        runner = Path(__file__).resolve().parents[1] / "scripts/agent_bash.py"
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-u", "-B", str(runner), "--log-dir", tmp, "--max-bytes", "9600", "--",
                 sys.executable, "-c", "print('noise' * 2000); print('late failure'); exit(4)"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8, check=False,
            )
            self.assertEqual(result.returncode, 4)
            log, = Path(tmp).glob("*.log")
            self.assertIn(str(log.resolve()).encode(), result.stdout[:1024])
            self.assertIn(b"late failure", log.read_bytes())
            replay = subprocess.check_output(
                [sys.executable, "-B", str(runner), "--from-log", str(log), "--max-bytes", "128"], timeout=5)
            self.assertIn(b"late failure", replay)

    def test_diff_and_matches_reveal_later_files_without_full_early_results(self) -> None:
        from scripts.output_views import choose_view, format_view
        self.assertEqual(choose_view(["git diff && make"]), "raw")
        self.assertEqual(choose_view(["git", "diff", "--", "a b"]), "diff")
        self.assertEqual(choose_view(["git", "--no-pager", "--no-optional-locks", "diff", "--", "."]), "diff")
        self.assertEqual(choose_view(["python3.12", "-B", "-m", "unittest", "discover"]), "checks")
        self.assertEqual(choose_view(["python3", "-c", "print('ok')", "-m", "unittest"]), "raw")
        diff = b"diff --git a/a b/a\n@@ -1 +1 @@\n-old\n" + b"+row\n" * 100 + b"diff --git a/b b/b\n@@ -1 +1 @@\n+bug\n"
        self.assertIn("+bug", format_view(diff, "diff", 125, fields=[]))
        hits = b"a:2:match\n" * 100 + b"b:3:other\n"
        result = format_view(hits, "matches", 100, fields=[])
        self.assertIn("101 matches in 2 files", result)
        self.assertIn("3:other", result)

    def test_partial_diff_samples_keep_both_signs_and_point_to_the_exact_saved_hunk(self) -> None:
        from scripts.output_views import format_diff

        first = ["diff --git a/a b/a", "@@ -1 +1 @@", "-old", "+new"]
        second = ["diff --git a/b b/b", "--- a/b", "+++ b/b", "@@ -1 +1 @@", "-before", "+after"]
        delete = ["@@ -8,6 +8,3 @@ café", "-one", "-two", "-three", "-four", "-five",
                  r"\ No newline at end of file", " unchanged", "+++new", "+later"]
        insert = ["@@ -22,3 +19,6 @@", "+one", "+two", "+three", "+four", "+five", " same", "---old", "-later"]
        raw = ("\n".join(first + second + delete + insert) + "\n").encode()
        sample = format_diff(raw, 1200)
        self.assertEqual(sample.splitlines(), [
            "#1 a", *first[1:], "#2 b", *second[3:],
            delete[0] + " [#2@7; 3 more]", "-one", "-two", "-three", "+++new",
            insert[0] + " [#2@17; 3 more]", "+one", "+two", "+three", "---old",
        ])
        for row, expected in ((7, delete), (17, insert)):
            full = format_diff(raw, 1200, file=2, hunk=row)
            self.assertEqual(full.splitlines()[1:], expected)

    def test_diff_markers_count_only_omitted_changes_and_require_a_replayable_patch(self) -> None:
        from scripts.output_views import format_diff

        rows = ["diff --git a/a b/a", "@@ -1,3 +1,4 @@", "-a", "+b", " same", "-c", "+d", "+e",
                "@@ -9,0 +11,6 @@", "+1", "+2", "+3", "+4", "+5", "+6"]
        raw = "\n".join(rows).encode()
        self.assertEqual(format_diff(raw, 1200).splitlines(), [
            "#1 a", rows[1] + " [#1@2; 1 more]", "-a", "+b", "-c", "+d",
            rows[8] + " [#1@9; 2 more]", "+1", "+2", "+3", "+4",
        ])
        for bad in (raw[:-3], b"not a patch\n" + raw, raw + b"\ndiff --git a/x b/x\nrename from x"):
            self.assertNotIn("[#", format_diff(bad, 1200))
        self.assertNotIn("[#", format_diff(raw, 127))

    def test_diff_prefers_sample_content_to_header_context_then_indexes_a_single_partial_hunk(self) -> None:
        from scripts.output_views import format_diff

        header = "@@ -1,5 +1 @@"
        changes = ["-α", "-β", "-γ", "-δ", "-ε", "+replacement"]
        prefix = "diff --git a/a b/a\n"
        base = prefix + header + " " + "context " * 11
        raw = "\n".join([base, *changes]).encode()
        budget = len("\n".join([base, *changes[:4]]).encode())
        self.assertGreaterEqual(budget, 128)
        result = format_diff(raw, budget)
        self.assertEqual(result, "#1 a\n" + header + " ... [#1@2; 2 more]\n-α\n-β\n-γ\n+replacement")
        names_only = format_diff(raw, budget + 12)
        self.assertTrue(names_only.startswith("#1 a\n" + header + " context "))
        self.assertIn("[#1@2; 2 more]\n-α\n-β\n-γ\n+replacement", names_only)
        index = format_diff(raw + b"x" * 200, budget)
        self.assertIn("#1 a +1 -5 | 2:-1,5 +1", index)
        self.assertLessEqual(len(index.encode()), budget)

    def test_crowded_diff_indexes_ranges_and_jumps_to_a_hunk_in_the_saved_file(self) -> None:
        from scripts.output_views import format_view

        raw = (
            "diff --git a/a b/a\n--- a/a\n+++ b/a\n"
            "@@ -1 +1 @@\n-old\n+" + "x" * 240 + "\n"
            "diff --git a/dir b/name b/dir b/name\n--- a/dir b/name\n+++ b/dir b/name\n"
            "@@ -1,2 +1,3 @@ setup\n unchanged\n---old\n+++new\n+extra\n"
            "@@ -25 +26,0 @@ cleanup\n-dropped\n\\ No newline at end of file\n"
        ).encode()
        full = format_view(raw, "diff", 1200, fields=[])
        self.assertIn("+extra\n@@ -25 +26,0 @@ cleanup\n-dropped", full)
        self.assertNotIn("--diff-file", full)
        index = format_view(raw, "diff", 190, fields=[])
        self.assertIn("Files: 2, hunks: 3", index)
        self.assertIn("#1 a +1 -1 | 4:-1 +1", index)
        self.assertIn("#2 dir b/name +2 -2 | 4:-1,2 +1,3; 9:-25 +26,0", index)
        with tempfile.TemporaryDirectory() as tmp, patch("scripts.agent_bash._spawn") as spawn:
            log = Path(tmp) / "patch.log"
            log.write_bytes(raw)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["--from-log", str(log), "--diff-file", "2", "--diff-start", "9"]), 0)
            self.assertEqual(out.getvalue().splitlines()[1:], [
                "@@ -25 +26,0 @@ cleanup", "-dropped", r"\ No newline at end of file",
            ])
            spawn.assert_not_called()
            self.assertEqual(log.read_bytes(), raw)

    def test_diff_hunk_replay_stops_at_the_next_header_and_keeps_patch_row_cursors(self) -> None:
        import re

        selected = ["@@ -10 +12,22 @@ café", "-old", r"\ No newline at end of file",
                    "+@@ -3 +3 @@ literal", *(f"+révision {i}" for i in range(21))]
        rows = ["diff --git a/a b/a", "@@ -1 +1 @@", "-previous", "+edit", *selected,
                "@@ -50 +73 @@ later", "-unrelated", "+secret", r"\ No newline at end of file",
                "diff --git a/b b/b", "@@ -1 +1 @@", "-second", "+file"]
        with tempfile.TemporaryDirectory() as tmp, patch("scripts.agent_bash._spawn") as spawn:
            log = Path(tmp) / "patch.log"
            raw = ("\n".join(rows) + "\n").encode()
            log.write_bytes(raw)
            args = ["--from-log", str(log), "--diff-file", "1", "--diff-hunk", "5", "--max-bytes", "128"]
            recovered = []
            while True:
                more = ["--diff-start", str(5 + len(recovered))] if recovered else []
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main([*args, *more]), 0)
                self.assertLessEqual(len(out.getvalue().encode()), 128)
                title, *body = out.getvalue().splitlines()
                self.assertIn("#1/2 hunk@5", title)
                cursor = re.fullmatch(r"\[more: --diff-start (\d+)\]", body[-1])
                if not cursor:
                    recovered.extend(body)
                    break
                self.assertGreater(len(body), 1)
                recovered.extend(body[:-1])
                self.assertEqual(int(cursor[1]), 5 + len(recovered))
                self.assertLess(len(recovered), len(selected))
            self.assertEqual(recovered, selected)
            self.assertEqual(log.read_bytes(), raw)
            spawn.assert_not_called()

    def test_diff_hunk_requires_an_exact_header_and_rejects_cross_hunk_cursors(self) -> None:
        from scripts.output_views import format_diff

        raw = (b"diff --git a/a b/a\n@@ -15 +15 @@\n-first\n+new\n@@ -26 +26 @@\n"
               b"-last\n+updated\n\\ No newline at end of file\n"
               b"diff --git a/b b/b\nBinary files a/b and b/b differ\n")
        self.assertEqual(format_diff(raw, 200, file=1, hunk=2).splitlines()[1:],
                         ["@@ -15 +15 @@", "-first", "+new"])
        self.assertEqual(format_diff(raw, 200, file=1, hunk=5, start=7).splitlines()[1:],
                         ["+updated", r"\ No newline at end of file"])
        for stale in (1, 5):
            with self.assertRaisesRegex(ValueError, "patch rows 2-4"):
                format_diff(raw, 128, file=1, hunk=2, start=stale)
        for file, hunk, start in ((None, 2, None), (1, 0, None), (1, 4, None), (1, 15, None),
                                  (1, 5, 4), (1, 5, 9), (2, 2, None)):
            with self.subTest(file=file, hunk=hunk, start=start), self.assertRaises(ValueError):
                format_diff(raw, 128, file=file, hunk=hunk, start=start)
        with contextlib.redirect_stderr(io.StringIO()), patch("scripts.agent_bash._open_log") as opened:
            for extra in ([], ["--diff-start", "2"], ["--diff-file", "1", "--match-start", "1"]):
                with self.assertRaises(SystemExit):
                    main(["--from-log", "unused", "--diff-hunk", "2", *extra])
            opened.assert_not_called()

    def test_diff_replay_pages_files_and_patch_rows_including_metadata(self) -> None:
        import re

        from scripts.output_views import format_diff

        sections = [
            "diff --git a/old b/new name\nsimilarity index 100%\nrename from old\nrename to new name",
            "diff --git a/mode b/mode\nold mode 100644\nnew mode 100755",
            "diff --git a/data b/data\nBinary files a/data and b/data differ",
            "diff --git a/empty b/empty\nnew file mode 100644",
            'diff --git "a/a\\nb" "b/a\\nb"\ndeleted file mode 100644',
            "diff --git a/a b/a\n@@ -0,0 +1,40 @@\n" + "\n".join(f"+café {i}" for i in range(40)),
        ]
        data = ("\n".join(sections) + "\n").encode()

        def pages(file=None):
            start = 1
            while True:
                page = format_diff(data, 128, file=file, start=start)
                self.assertLessEqual(len(page.encode()), 128)
                rows = page.splitlines()[1:]
                more = re.fullmatch(r"\[more: --diff-start (\d+)\]", rows[-1])
                if not more:
                    yield from rows
                    return
                yield from rows[:-1]
                self.assertGreater(int(more[1]), start)
                start = int(more[1])

        self.assertEqual(list(pages()), [
            "#1 a/old b/new name rename", "#2 mode old mode 100644 new mode 100755",
            "#3 data binary", "#4 empty new file mode 100644",
            '#5 "a/a\\nb" "b/a\\nb" deleted file mode 100644', "#6 a +40 -0 | 2:-0,0 +1,40",
        ])
        for number, section in enumerate(sections, 1):
            self.assertEqual(list(pages(number)), section.splitlines())

    def test_diff_selection_rejects_mixed_and_truncated_logs_and_incompatible_selectors(self) -> None:
        from scripts.output_views import MAX_SCAN, format_diff

        raw = b"diff --git a/a b/a\n@@ -1 +1 @@\n-old\n+new\n"
        for bad in (b"PRIVATE\n" + raw, raw + b"PRIVATE", raw[:-5], raw + b"+extra\n",
                    raw + b"diff --git a/x b/y\nrename from x\n", raw + b"@@ -2,3 +2 @@\n",
                    b"x" * (MAX_SCAN + 1)):
            with self.assertRaises(ValueError) as caught:
                format_diff(bad, 128, file=1)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for file, start in ((0, 1), (1, 0), (2, 1), (1, 5), (None, 2)):
            with self.assertRaises(ValueError):
                format_diff(raw, 128, file=file, start=start)
        with contextlib.redirect_stderr(io.StringIO()), patch("scripts.agent_bash._open_log") as opened:
            for extra in (["--match-file", "1"], ["--failure-start", "1"], ["--max-bytes", "127"],
                          ["--view", "checks"], ["--", "git", "diff"]):
                with self.assertRaises(SystemExit):
                    main(["--from-log", "unused", "--diff-start", "1", *extra])
            opened.assert_not_called()

    def test_search_replay_pages_files_and_individual_hits_without_running_commands(self) -> None:
        import re

        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "hits.log"
            entries = [f"src/f {i}.py:{i}:example {i}" for i in range(1, 18)]
            entries.extend(f"src/f 7.py:{n}:écho {n}" for n in range(18, 47))
            original = "\n".join(entries).encode()
            log.write_bytes(original)

            def pages(*args):
                start = 1
                while True:
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output), patch("scripts.agent_bash.run_bash") as run:
                        self.assertEqual(main(["--from-log", str(log), "--max-bytes", "150",
                                               "--match-start", str(start), *args]), 0)
                    run.assert_not_called()
                    text = output.getvalue()
                    self.assertLessEqual(len(text.encode()), 150)
                    rows = text.splitlines()[1:]
                    more = re.fullmatch(r"\[more: --match-start (\d+)\]", rows[-1])
                    if not more:
                        yield from rows
                        return
                    yield from rows[:-1]
                    self.assertGreater(int(more[1]), start)
                    start = int(more[1])

            index = list(pages())
            self.assertEqual([row.split(" ")[0] for row in index], [f"#{i}" for i in range(1, 18)])
            self.assertIn("#7 src/f 7.py:7 (30)", index)
            self.assertEqual(list(pages("--match-file", "7")),
                             [s.split(":", 1)[1] for s in entries if s.startswith("src/f 7.py:")])
            self.assertEqual(log.read_bytes(), original)

    def test_match_selection_rejects_mixed_logs_and_can_advance_past_an_oversized_hit(self) -> None:
        from scripts.output_views import MAX_SCAN, format_matches

        data = ("src.py:14:" + "界" * 200 + "\nsrc.py:27:found\n").encode()
        first = format_matches(data, 128, file=1)
        self.assertLessEqual(len(first.encode()), 128)
        self.assertIn("--match-start 2", first)
        self.assertIn("27:found", format_matches(data, 128, file=1, start=2))
        for bad, file, start in ((data, 2, 1), (data, 1, 0), (data, 1, 3), (data + b"PRIVATE", 1, 1),
                                 (b"x" * (MAX_SCAN + 1), 1, 1)):
            with self.assertRaises(ValueError) as caught:
                format_matches(bad, 128, file=file, start=start)
            self.assertNotIn("PRIVATE", str(caught.exception))

    def test_pr_snapshot_preserves_distinct_checks_pinned_refs_and_returned_paths(self) -> None:
        from scripts.output_views import choose_view, format_view

        self.assertEqual(choose_view(["gh", "pr", "view", "42", "--json", "number,state"]), "raw")
        check = {"__typename": "CheckRun", "name": "build", "status": "COMPLETED", "conclusion": "SUCCESS"}
        pr = {
            "number": 42, "state": "OPEN", "isDraft": True, "reviewDecision": "CHANGES_REQUESTED",
            "mergeStateStatus": "BLOCKED", "baseRefName": "main", "baseRefOid": "1" * 40,
            "headRefName": "feature", "headRefOid": "2" * 40, "mergeCommit": None,
            "statusCheckRollup": [
                check, dict(check, conclusion="FAILURE", detailsUrl="https://example.test/job/72"),
                dict(check, status="IN_PROGRESS", conclusion=""), dict(check, conclusion="SKIPPED"),
                {"__typename": "StatusContext", "context": "external", "state": "PENDING"},
            ],
            "commits": [{"oid": "2" * 40, "messageBody": "PRIVATE", "authors": [{"email": "PRIVATE"}]}],
            "files": [{"path": "src/alpha.py"}, {"path": "src/β\nSUCCESS"}], "changedFiles": 5,
        }
        data = json.dumps(pr).encode()
        text = format_view(data, "pr", 1200, fields=[])
        for value in ("PR #42 OPEN draft=True merge=BLOCKED review=CHANGES_REQUESTED",
                      'base "main" ' + "1" * 40, 'head "feature" ' + "2" * 40,
                      "Checks returned: 5", 'FAILURE "build" "https://example.test/job/72"',
                      'IN_PROGRESS "build"', 'PENDING "external"', 'SKIPPED "build"', 'SUCCESS "build"',
                      "Paths returned: 2/5", '"src/alpha.py"', json.dumps("src/β\nSUCCESS")):
            self.assertIn(value, text)
        self.assertEqual(text.count("2" * 40), 2)
        self.assertNotIn("PRIVATE", text)
        self.assertNotIn("mergeCommit", text)
        pending = dict(check, status="QUEUED", conclusion=None)
        busy = dict(pr, statusCheckRollup=[pending] * 64 + pr["statusCheckRollup"])
        snapshot = format_view(json.dumps(busy).encode(), "pr", 512, fields=[])
        self.assertIn("64 QUEUED", snapshot)
        self.assertIn('FAILURE "build" "https://example.test/job/72"', snapshot)
        self.assertTrue(snapshot.endswith("\n..."))
        for budget in (1, 128, 256, 384, len(text) - 1):
            clipped = format_view(data, "pr", budget, fields=[])
            self.assertLessEqual(len(clipped.encode()), budget)
            self.assertEqual(clipped.splitlines()[:-1], text.splitlines()[:len(clipped.splitlines()) - 1])
            self.assertTrue(clipped.endswith("..."[:budget]))

    def test_pr_replay_marks_missing_or_malformed_data_and_never_returns_raw_metadata(self) -> None:
        from scripts.output_views import MAX_SCAN, format_view

        pr = {
            "number": 14, "state": "MERGED", "isDraft": False, "reviewDecision": "",
            "mergeStateStatus": "UNKNOWN", "baseRefName": "main", "baseRefOid": "a" * 40,
            "headRefName": "topic", "headRefOid": "b" * 40, "mergeCommit": {"oid": "c" * 40},
            "statusCheckRollup": [], "body": "PRIVATE",
        }
        for broken in ([], {**pr, "reviewDecision": False}, {**pr, "headRefOid": "bad"},
                       {**pr, "isDraft": "false"}, {**pr, "statusCheckRollup": None},
                       {**pr, "statusCheckRollup": [{"__typename": "Other", "name": "PRIVATE"}]},
                       {**pr, "files": [{"path": "PRIVATE"}], "changedFiles": 0},
                       {k: v for k, v in pr.items() if k != "statusCheckRollup"}):
            text = format_view(json.dumps(broken).encode(), "pr", 512, fields=[])
            self.assertIn("Invalid or incomplete", text)
            self.assertNotIn("PRIVATE", text)
        with tempfile.TemporaryDirectory() as tmp:
            payload = json.dumps(pr)
            result = run_bash(f"printf '%s' '{payload}'; exit 4", view="pr", max_bytes=512, log_dir=Path(tmp))
            self.assertEqual(result.return_code, 4)
            self.assertIn("Checks returned: 0 (no results)", result.output)
            self.assertIn("mergeCommit " + "c" * 40, result.output)
            self.assertNotIn("PRIVATE", result.output)
            self.assertEqual(result.log_file.read_text(), payload)
            runner = Path(__file__).resolve().parents[1] / "scripts/agent_bash.py"
            replay = [sys.executable, "-B", str(runner), "--from-log", str(result.log_file), "--view", "pr"]
            self.assertEqual(subprocess.check_output(replay, timeout=8).decode(), result.output)
            result.log_file.write_bytes(b"PRIVATE" + b" " * MAX_SCAN)
            self.assertIn(b"scan limit", subprocess.check_output(replay, timeout=8))

    def test_ci_watch_tracks_last_state_per_job_and_retains_failure_evidence(self) -> None:
        from scripts.output_views import choose_view, format_view

        self.assertEqual(choose_view(["gh", "pr", "checks", "12", "--watch"]), "ci")
        self.assertEqual(choose_view(["gh", "pr", "checks", "--json=name,state"]), "raw")
        banner = b"Refreshing checks status every 10 seconds. Press Ctrl+C to quit.\n\n"
        pending = b"build\tpending\t0\thttps://example.test/1\t\n"
        passed = b"build\tpass\t15s\thttps://example.test/1\t\n"
        failed = b"build\tfail\t11s\thttps://example.test/2\tcompile failed\n"
        raw = (banner + pending) * 120 + (banner + passed + failed) * 2
        summary = format_view(raw, "ci", 220, fields=[])
        self.assertIn("2 checks (1 fail, 1 pass)", summary)
        self.assertEqual(summary.count("pass build 15s"), 1)
        self.assertIn("fail build 11s https://example.test/2 compile failed", summary)
        self.assertNotIn("pending", summary)
        self.assertLess(summary.index("fail build"), summary.index("pass build"))
        recovered = format_view(failed + passed.replace(b"/1", b"/2"), "ci", 220, fields=[])
        self.assertIn("earlier failure", recovered)
        mixed = format_view(raw + b"gh: connection closed", "ci", 180, fields=[])
        self.assertIn("Unrecognized CI output", mixed)
        self.assertIn("connection closed", mixed)
        self.assertNotIn("Last seen", mixed)
        unlinked = b"lint\tfail\t10s\t\tprovider A\nlint\tpass\t12s\t\tprovider B\n"
        ambiguous = format_view(unlinked, "ci", 200, fields=[])
        self.assertNotIn("Last seen", ambiguous)
        self.assertIn("without a job URL", ambiguous)
        self.assertIn("provider A", ambiguous)
        self.assertIn("provider B", ambiguous)

    def test_brief_ci_counts_jobs_and_keeps_exceptions_in_whole_rows(self) -> None:
        from scripts.output_views import format_view

        raw = (
            "test\tpending\t0\thttps://example.test/1\t\n"
            "test\tpass\t4s\thttps://example.test/1\t\n"
            "test\tcancel\t3s\thttps://example.test/2\t\n"
            "test\tpass\t7s\thttps://example.test/2\tretry\n"
            "docs\tskipping\t0\t\t\n"
            "queue\tpending\t0\thttps://example.test/3\t\n"
            "build\tcancel\t5s\thttps://example.test/4\t\n"
            "café\tfail\t5s\thttps://example.test/5\tbad input\n"
        ).encode()
        summary = format_view(raw, "ci-brief", 800, fields=[])
        self.assertEqual(len(summary.splitlines()), 6, summary)
        head, failure, cancel, pending, skipped, recovered = summary.splitlines()
        self.assertIn("6 checks (1 fail, 1 cancel, 1 pending, 1 skipping, 2 pass)", head)
        self.assertIn("1 earlier failure/cancel", head)
        self.assertNotIn("test/1", summary)
        self.assertEqual(failure, "fail café 5s https://example.test/5 bad input")
        self.assertIn("cancel build 5s https://example.test/4", cancel)
        self.assertIn("pending queue 0 https://example.test/3", pending)
        self.assertIn("skipping docs", skipped)
        self.assertIn("pass test 7s (earlier failure/cancel) https://example.test/2 retry", recovered)
        green = format_view(raw.partition(b"docs\t")[0], "ci-brief", 200, fields=[])
        self.assertIn("2 checks (2 pass); 1 earlier failure/cancel", green)
        self.assertIn(recovered, green)
        first = f"{head}\n{failure}\n..."
        budget = len(first.encode())
        self.assertEqual(format_view(raw, "ci-brief", budget, fields=[]), first)
        self.assertEqual(format_view(raw, "ci-brief", budget - 1, fields=[]), head + "\n...")

    def test_brief_ci_keeps_ambiguous_output_and_transport_errors(self) -> None:
        from scripts.output_views import format_view

        passed = b"docs\tpass\t3s\t\t\n"
        for raw in (b"", passed * 2, passed + b"gh: connection closed", passed + b"test\tfail\t"):
            with self.subTest(raw=raw):
                output = format_view(raw, "ci-brief", 200, fields=[])
                self.assertEqual(output, format_view(raw, "ci", 200, fields=[]))
                self.assertNotIn("Last seen:", output)

    def test_brief_ci_keeps_exit_status_and_replays_passed_jobs_without_rerunning(self) -> None:
        from scripts.output_views import MAX_SCAN, format_view

        passed = "docs\tpass\t3s\thttps://example.test/1\t\nbuild\tpass\t9s\thttps://example.test/2\t\n"
        with tempfile.TemporaryDirectory() as tmp:
            code = f"import sys; sys.stdout.write({passed!r}); sys.exit(8)"
            args = ["--log-dir", tmp, "--view", "ci-brief", "--", sys.executable, "-c", code]
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(args), 8)
            self.assertEqual(out.getvalue(), "Last seen: 2 checks (2 pass)")
            (log,) = Path(tmp).glob("*.log")
            self.assertEqual(log.read_text(), passed)
            path = f"Preview (ci-brief); full output: {log.resolve()}"
            self.assertIn(path, err.getvalue())
            nested = (path + "\n" + "warning: noise\n" * 80 + "error: command failed\n").encode()
            self.assertIn(path, format_view(nested, "checks", max(320, 3 * len(path.encode())), fields=[]))
            with patch("scripts.agent_bash._spawn") as spawn:
                with contextlib.redirect_stdout(io.StringIO()) as full:
                    self.assertEqual(main(["--from-log", str(log), "--view", "ci"]), 0)
                self.assertIn("pass build 9s", full.getvalue())
                self.assertIn("pass docs 3s", full.getvalue())
                log.write_bytes(b"PRIVATE" + b" " * MAX_SCAN)
                with contextlib.redirect_stdout(io.StringIO()) as large:
                    self.assertEqual(main(["--from-log", str(log), "--view", "ci-brief"]), 0)
                self.assertIn("scan limit", large.getvalue())
                self.assertNotIn("PRIVATE", large.getvalue())
                spawn.assert_not_called()

    def test_actions_recovers_a_failed_command_and_the_callers_line_from_both_log_formats(self) -> None:
        from scripts.output_views import choose_view, format_view

        cli = ["gh", "run", "view", "42", "--job", "18", "--log-failed"]
        self.assertEqual(choose_view(cli), "actions")
        for args in (cli[:-1], [*cli, "--json=jobs"], [*cli, "--web"], [" ".join(cli)]):
            self.assertEqual(choose_view(args), "raw")
        path = "/home/runner/work/service/service/test/menu.py"
        lines = [
            "\ufeff2026-05-07T12:15:20.0000001Z ##[group]Run npm test",
            "2026-05-07T12:15:20.1000000Z ##[endgroup]",
            *(["2026-05-07T12:15:21.0000000Z warning: unrelated setup"] * 200),
            "2026-05-07T12:15:22.2100000Z > python3 test/menu.py --mode review",
            "2026-05-07T12:15:22.2200000Z ",
            "2026-05-07T12:15:23.2500000Z Traceback (most recent call last):",
            f'2026-05-07T12:15:23.2500001Z   File "{path}", line 402, in main',
            f'2026-05-07T12:15:23.2500002Z   File "{path}", line 273, in check_review',
            '2026-05-07T12:15:23.2500003Z     wait("Ready")',
            f'2026-05-07T12:15:23.2500004Z   File "{path}", line 88, in wait',
            "2026-05-07T12:15:23.2500005Z \x1b[31mRuntimeError: missing résumé\x1b[0m",
            "2026-05-07T12:15:23.2500006Z ##[error]Process completed with exit code 1.",
            "2026-05-07T12:15:23.2600000Z Cleaning up",
        ]
        for prefix in ("", "quick (3.12)\tReview menu\t"):
            raw = "".join(prefix + line + "\r\n" for line in lines).encode()
            summary = format_view(raw, "actions", 512, fields=[])
            self.assertEqual("quick (3.12) / Review menu" in summary, bool(prefix))
            self.assertIn("> python3 test/menu.py --mode review", summary)
            self.assertIn("RuntimeError: missing résumé", summary)
            self.assertIn(f"{path}:273, in check_review -> :88, in wait", summary)
            self.assertIn("exit code 1", summary)
            self.assertNotIn("unrelated", summary)
            self.assertNotIn("\x1b", summary)
            self.assertNotIn("2026-", summary)
            for budget in (1, 127, 181, 512):
                self.assertLessEqual(len(format_view(raw, "actions", budget, fields=[]).encode()), budget)

    def test_actions_keeps_steps_separate_and_marks_partial_or_unknown_logs(self) -> None:
        from scripts.output_views import format_view

        stamp = "2026-05-07T12:15:20Z "
        one = "mac\tCheck\t" + stamp
        two = "linux\tCheck\t" + stamp
        data = (one + "unrelated\n" + two + "src/jobs.ts:11: invalid option\n"
                + two + "##[error]compile failed\n" + one + "##[error]test missing\n"
                + "mac\tCleanup\t" + stamp + "##[error]could not remove scratch\n")
        summary = format_view(data.encode(), "actions", 512, fields=[])
        self.assertEqual(summary.splitlines(), [
            "Actions error annotations: 3", "linux / Check", "src/jobs.ts:11: invalid option",
            "##[error]compile failed", "mac / Check", "##[error]test missing",
            "mac / Cleanup", "##[error]could not remove scratch",
        ])
        for raw in (data + "gh: connection lost", data + stamp + "more", one + "no marker",
                    "##[error]not an Actions timestamp", ""):
            text = format_view(raw.encode(), "actions", 512, fields=[])
            self.assertIn("inspect log", text)
            self.assertNotIn("Actions error annotations:", text)
            self.assertIn(raw.rstrip(), text)

    def test_actions_reserves_each_jobs_annotation_before_showing_long_excerpts(self) -> None:
        from scripts.output_views import format_view

        lines = [f"{job}\tBuild\t2026-07-07T12:00:00Z {message}" for job, code in
                 (("linux", 9), ("mac", 4), ("windows", 7))
                 for message in ("compile " + job * 500, f"##[error]exit {code}")]
        raw = "\n".join(lines).encode()
        summary = format_view(raw, "actions", 152, fields=[])
        self.assertLessEqual(len(summary.encode()), 152)
        for job, code in (("linux", 9), ("mac", 4), ("windows", 7)):
            self.assertIn(f"{job} / Build\n...\n##[error]exit {code}", summary)
        smaller = format_view(raw, "actions", 90, fields=[])
        self.assertIn("linux / Build\n...\n##[error]exit 9\n...", smaller)
        self.assertNotIn("exit 7", smaller)

    def test_actions_keeps_only_reported_json_problems_before_make_exits(self) -> None:
        from scripts.output_views import format_view

        report = {
            "result": "FAIL",
            "checks": [{"result": "FAIL", "problems": ["nested output"], "stdout": "noise" * 1500}],
            "problems": ["missing worker", "invalid alias\nsecond row"],
            "warnings": ["not a failure"] * 80,
            "profile": "full",
        }
        wrapper = ["make[1]: *** [Makefile:48: validate] Error 1", "make: *** [ci] Error 2"]

        def preview(body):
            lines = ["running smoke test", *body.splitlines(), "", *wrapper, "##[error]Process exited with code 2."]
            raw = "\n".join("validate\tInstall\t2026-05-07T12:15:20Z " + line for line in lines)
            return format_view(raw.encode(), "actions", 512, fields=[])

        for indent in (None, 2):
            rows = preview(json.dumps(report, indent=indent)).splitlines()
            self.assertEqual(rows[1], "validate / Install")
            self.assertEqual(json.loads(rows[2]), {"result": "FAIL", "problems": report["problems"]})
            self.assertEqual(rows[3:], [*wrapper, "##[error]Process exited with code 2."])
        for data in (json.dumps(report, indent=2)[:-1], json.dumps(dict(report, result="PASS"), indent=2),
                     json.dumps(dict(report, problem_count=3), indent=2),
                     json.dumps(report, indent=2) + "\nanother command",
                     json.dumps(dict(report, problems=[{"text": "missing worker"}]), indent=2)):
            out = preview(data)
            self.assertNotIn("missing worker", out)
            self.assertIn(wrapper[0], out)

    def test_actions_summarizes_only_a_complete_adjacent_unittest_report(self) -> None:
        from scripts.output_views import format_view

        lines = ["=" * 70, "FAIL: test_parse (t.Load.test_parse) (region='west')", "-" * 70,
                 "Traceback (most recent call last):", '  File "test_queue.py", line 45, in test_parse',
                 "AssertionError: missing shard", "", "Stdout:", "RuntimeError: unrelated captured text", "",
                 "=" * 70, "ERROR: test_load (t.Load.test_load)", "-" * 70,
                 '  File "test_queue.py", line 53, in test_load', "ValueError: unknown tenant", "",
                 "-" * 70, "Ran 9 tests in 0.021s", "", "FAILED (failures=1, errors=1)",
                 "make: *** [tests] Error 1", "##[error]Process completed with exit code 2."]
        raw = "\n".join("2026-05-07T12:15:20Z " + line for line in lines).encode()
        summary = format_view(raw, "actions", 512, fields=[])
        self.assertIn("#1 FAIL: test_parse (region='west')", summary)
        self.assertIn("AssertionError: missing shard | test_queue.py:45", summary)
        self.assertIn("#2 ERROR: test_load", summary)
        self.assertIn("ValueError: unknown tenant | test_queue.py:53", summary)
        self.assertNotIn("unrelated", summary)
        self.assertIn("FAILED (failures=1, errors=1)", summary)
        self.assertIn("exit code 2", summary)
        self.assertNotIn("--failure", summary)
        common = format_view(raw.replace(b"line 53", b"line 45"), "actions", 512, fields=[])
        self.assertIn("Shared location: test_queue.py:45", common)
        self.assertEqual(common.count("test_queue.py:45"), 1)
        self.assertIn("ValueError: unknown tenant", common)
        for damaged in (raw.replace(b"errors=1", b"errors=2"), raw.replace(b"Ran 9", b"Lost 9"),
                        raw.replace(b"make: ***", b"cleaning after another step:")):
            self.assertNotIn("missing shard", format_view(damaged, "actions", 512, fields=[]))

    def test_actions_replays_the_original_log_and_keeps_the_process_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = "printf '2026-05-07T12:15:20Z ##[error]lint failed\\n'; exit 5"
            result = run_bash(script, log_dir=Path(tmp), view="actions", max_bytes=512)
            self.assertEqual(result.return_code, 5)
            self.assertIn("##[error]lint failed", result.output)
            log = result.log_file
            self.assertIsNotNone(log)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--from-log", str(log), "--view", "actions"]), 0)
            self.assertEqual(output.getvalue(), result.output)
            self.assertEqual(log.read_bytes(), b"2026-05-07T12:15:20Z ##[error]lint failed\n")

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
                              log_dir=Path(temporary), max_bytes=15)
            self.assertEqual(result.return_code, 3)
            self.assertEqual(result.output, "start\n…\ne-end")
            self.assertEqual(result.log_file.read_text(), "start-middle-end")
            self.assertEqual(result.log_file.stat().st_mode & 0o077, 0)

    def test_raw_budget_includes_marker_and_replacement_characters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "binary"
            log.write_bytes(b"\xff" * 5 + "🙂".encode() * 3 + b"\xff")
            for budget in (1, 6, 7, 12, 20):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(["--from-log", str(log), "--max-bytes", str(budget)]), 0)
                self.assertLessEqual(len(out.getvalue().encode()), budget)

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
