from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from scripts.evaluate_efficiency import brief_report, compare_results, main


def row(
    task_id: str,
    *,
    passed: bool = True,
    turns: int = 3,
    prompt_tokens: int = 100,
    completion_tokens: int = 20,
    cached_prompt_tokens: int = 50,
    cost_usd: float = 0.01,
) -> dict[str, object]:
    return {
        "task_id": task_id,
        "passed": passed,
        "turns": turns,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cached_prompt_tokens": cached_prompt_tokens,
        "cost_usd": cost_usd,
    }


class EfficiencyEvaluationTests(unittest.TestCase):
    def test_order_breakdown_matches_stems_and_counts_reversals_before_aggregation(self) -> None:
        a, b = "PRIVATE:one", "PRIVATE:two"
        ids = [f"{task}:{order}" for task in (a, b) for order in ("baseline-first", "candidate-first")]
        data = {
            "baseline": [dict(row(name), elapsed_seconds=4.0, tools=["PRIVATE"]) for name in ids],
            "candidate": [
                dict(row(ids[i], prompt_tokens=90, cached_prompt_tokens=reads, turns=turns),
                     elapsed_seconds=seconds, tools=["PRIVATE"])
                for i, reads, turns, seconds in [(2, 60, 3, 4.0), (0, 0, 2, 5.0), (3, 0, 3, 6.0), (1, 60, 4, 2.0)]
            ],
        }
        for compact in (False, True):
            original = compare_results(data, compact=compact, strict_tasks=True)
            report = compare_results(data, compact=compact, strict_tasks=True, by_order=True)
            order = report["comparison"].pop("by_order")
            self.assertEqual(report, original)
            self.assertNotIn("PRIVATE", json.dumps(order))
            self.assertEqual(order["pairs"], 2)
            for name in ("baseline-first", "candidate-first"):
                self.assertEqual(order[name]["uncached_prompt_tokens"], 20)
                self.assertEqual(order[name]["cached_prompt_tokens"], -40)
                self.assertEqual(order[name]["tool_calls"], 0)
            self.assertEqual(order["opposite_signs"]["uncached_prompt_tokens"], 2)
            self.assertEqual(order["opposite_signs"]["elapsed_seconds"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pair.json"
            path.write_text(json.dumps(data))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["--input", str(path), "--brief", "--by-order", "--strict-tasks"]), 1)
            text = out.getvalue()
            self.assertNotIn("PRIVATE", text)
            self.assertIn("baseline-first/candidate-first; pairs=2", text)
            self.assertIn("turns -1/+1 (1 opposite)", text)
            self.assertIn("seconds +1.0/+0.0 (1 opposite)", text)
            self.assertIn("uncached +20/+20 (2 opposite)", text)
            self.assertIn("task_turn_regression", text)

    def test_by_order_requires_both_trials_and_omits_unmeasured_metrics(self) -> None:
        for names in (["x"], ["x:baseline-first"], ["x:baseline-first", "y:candidate-first"],
                      [":baseline-first", ":candidate-first"]):
            data = {arm: [row(name) for name in names] for arm in ("baseline", "candidate")}
            self.assertTrue(compare_results(data)["passed"])
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, "--by-order"):
                compare_results(data, by_order=True)
        rows = [dict(row(name, turns=2), session_prompts=[[[25, 0], [75, 50]]])
                for name in ("task:candidate-first", "task:baseline-first")]
        data = {"baseline": rows, "candidate": rows}
        report = compare_results(data, by_order=True, compact=True)
        full = compare_results(data, by_order=True)
        self.assertIn("followups", full["tasks"]["task:candidate-first"]["delta"])
        self.assertEqual(full["comparison"], report["comparison"])
        self.assertTrue(report["passed"])
        self.assertNotIn("elapsed_seconds", report["comparison"]["by_order"]["baseline-first"])
        self.assertNotIn("seconds", brief_report(report))
        self.assertNotIn("opposite", brief_report(report))

    def test_removed_intermediate_request_does_not_look_like_a_gained_read_on_resume(self) -> None:
        first, tool, extra, resume = [1400, 0], [1600, 1280], [1800, 0], [2000, 1536]
        before = dict(row("PRIVATE", turns=4, prompt_tokens=6800, cached_prompt_tokens=2816),
                      session_prompts=[[first, tool, extra, resume]], user_turn_steps=[3, 1])
        after = dict(row("PRIVATE", turns=3, prompt_tokens=5000, cached_prompt_tokens=2816),
                     session_prompts=[[first, tool, resume]], user_turn_steps=[2, 1])
        data = {"baseline": [before], "candidate": [after]}
        report = compare_results(data, compact=True, strict_tasks=True)
        self.assertTrue(report["passed"])
        groups = report["comparison"]["followups"]
        self.assertEqual(groups, compare_results(data)["tasks"]["PRIVATE"]["delta"]["followups"])
        for group in ("paired", "resumed"):
            self.assertEqual(groups[group]["baseline_requests"], 1)
            self.assertEqual(groups[group]["gained_read_positions"], 0)
            self.assertEqual(groups[group]["cached_prompt_tokens"], 0)
        self.assertEqual(groups["extra"]["uncached_prompt_tokens"], -1800)
        self.assertIn("resumed 1/1 -> 1/1 (reads +0, uncached +0)", brief_report(report))
        self.assertNotIn("PRIVATE", brief_report(report))
        self.assertNotIn("user_turn_steps", json.dumps(report))
        reverse = compare_results({"baseline": [after], "candidate": [before]})
        self.assertEqual(reverse["flags"][0]["code"], "turn_count_regression")
        self.assertEqual(reverse["comparison"]["followups"]["extra"]["uncached_prompt_tokens"], 1800)

    def test_same_request_count_can_hide_an_extra_step_and_a_removed_message(self) -> None:
        first, step, resume, result = [20, 0], [10, 0], [30, 25], [40, 25]
        before = dict(row("task", turns=4), session_prompts=[[first, resume, result, step]],
                      user_turn_steps=[1, 2, 1])
        after = dict(row("task", turns=4), session_prompts=[[first, step, resume, result]],
                     user_turn_steps=[2, 2])
        report = compare_results({"baseline": [before], "candidate": [after]}, compact=True)
        groups = report["comparison"]["followups"]
        self.assertEqual(groups["extra"]["uncached_prompt_tokens"], 10)
        self.assertEqual(groups["extra_resume"]["uncached_prompt_tokens"], -10)
        self.assertEqual(groups["resumed"]["lost_read_positions"], 0)
        self.assertEqual(groups["paired"]["gained_read_positions"], 0)
        for key, value in report["comparison"]["prompt_delta_by_phase"]["followup"].items():
            self.assertEqual(sum(group[key] for group in groups.values()), value)

    def test_grouped_message_with_no_boundaries_does_not_pair_with_a_resumption(self) -> None:
        grouped = dict(row("lookup"), session_prompts=[[[30, 0], [30, 20], [40, 30]]])
        split = dict(grouped, user_turn_steps=[2, 1])
        report = compare_results({"baseline": [split], "candidate": [grouped]}, compact=True)
        groups = report["comparison"]["followups"]
        self.assertNotIn("resumed", groups)
        self.assertEqual(groups["paired"]["baseline_requests"], 1)
        self.assertIn("extra_resume 1/1 -> none (reads -30, uncached -10)", brief_report(report))
        self.assertIn("extra none -> 1/1 (reads +30, uncached +10)", brief_report(report))

    def test_rejects_invalid_or_ambiguous_user_turn_steps(self) -> None:
        good = dict(row("task"), session_prompts=[[[30, 0], [30, 20], [40, 30]]])
        invalid = (None, [], 3, "3", [2], [2, 2], [0, 3], [-1, 4], [True, 2], [1.0, 2], [[3]])
        for bad in [*(dict(good, user_turn_steps=v) for v in invalid),
                    dict(row("task"), user_turn_steps=[2, 1]),
                    dict(good, user_turn_steps=[2, 1], session_prompts=[[[30, 0], [30, 20]], [[40, 30]]])]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "user_turn_steps"):
                compare_results({"baseline": [good], "candidate": [bad]})

    def test_fewer_requests_and_lost_reads_at_common_positions_are_separate(self) -> None:
        before = dict(row("PRIVATE_A", turns=3, prompt_tokens=4800, cached_prompt_tokens=2800),
                      session_prompts=[[[1500, 0], [1600, 1400], [1700, 1400]]])
        after = dict(row("PRIVATE_A", turns=2, prompt_tokens=3000, cached_prompt_tokens=0),
                     session_prompts=[[[1450, 0], [1550, 0]]])
        data = {"baseline": [before], "candidate": [after]}
        compact = compare_results(data, compact=True, strict_tasks=True)
        full = compare_results(data, strict_tasks=True)
        groups = compact["comparison"]["followups"]
        self.assertEqual(groups, full["tasks"]["PRIVATE_A"]["delta"]["followups"])
        self.assertEqual(groups["paired"]["cached_prompt_tokens"], -1400)
        self.assertEqual(groups["paired"]["uncached_prompt_tokens"], 1350)
        self.assertEqual(groups["extra"]["uncached_prompt_tokens"], -300)
        self.assertEqual(compact["comparison"]["uncached_prompt_token_delta"], 1000)
        self.assertEqual(compact["baseline"]["initial_prompt_tokens"], 1500)
        self.assertIn("paired 1/1 -> 0/1 (reads -1400, uncached +1350)", brief_report(compact))
        self.assertIn("extra 1/1 -> none (reads -1400, uncached -300)", brief_report(compact))
        self.assertNotIn("PRIVATE", json.dumps(compact))
        self.assertNotIn("session_prompts", json.dumps(full))
        for item in (before, after):
            del item["session_prompts"]
        previous = compare_results(data, compact=True, strict_tasks=True)
        self.assertEqual(compact["flags"], previous["flags"])
        self.assertFalse(compact["passed"])

    def test_aligns_within_each_task_even_when_opposing_changes_cancel(self) -> None:
        longer = dict(row("PRIVATE_A"), session_prompts=[[[30, 10], [30, 20], [40, 20]]])
        shorter = dict(row("PRIVATE_A", turns=2, cached_prompt_tokens=10),
                       session_prompts=[[[30, 10], [70, 0]]])
        data = {"baseline": [longer, dict(shorter, task_id="PRIVATE_B")],
                "candidate": [dict(longer, task_id="PRIVATE_B"), shorter]}
        report = compare_results(data, compact=True)
        self.assertEqual(report["flags"][0]["code"], "task_turn_regression")
        groups = report["comparison"]["followups"]
        self.assertEqual(groups["paired"]["baseline_requests"], 2)
        self.assertEqual(groups["extra"]["candidate_requests"], 1)
        self.assertEqual(groups["extra"]["baseline_requests"], 1)
        self.assertIn("paired 1/2 -> 1/2 (lost 1, gained 1)", brief_report(report))
        self.assertNotIn("PRIVATE", brief_report(report))
        for key, value in report["comparison"]["prompt_delta_by_phase"]["followup"].items():
            self.assertEqual(sum(group[key] for group in groups.values()), value)

    def test_does_not_pair_worker_sessions_with_direct_requests(self) -> None:
        one = dict(row("direct", turns=2), session_prompts=[[[60, 20], [40, 30]]], user_turn_steps=[1, 1])
        split = dict(row("direct"), session_prompts=[[[20, 10]], [[30, 0], [50, 40]]],
                     initial_prompt_tokens=50, initial_cached_prompt_tokens=10)
        report = compare_results({"baseline": [one], "candidate": [split]}, compact=True)
        self.assertEqual(list(report["comparison"]["followups"]), ["multi_session"])
        counts = report["comparison"]["followups"]["multi_session"]
        self.assertEqual((counts["baseline_requests"], counts["candidate_requests"]), (1, 1))
        self.assertEqual(counts["cached_prompt_tokens"], 10)
        self.assertNotIn("lost_read_positions", counts)
        self.assertEqual(report["comparison"]["prompt_delta_by_phase"]["initial"]["cached_prompt_tokens"], -10)
        first = dict(row("one", turns=1), session_prompts=[[[100, 50]]])
        self.assertNotIn("followups", compare_results({"baseline": [first], "candidate": [first]})["comparison"])

    def test_rejects_malformed_partial_or_inconsistent_session_counters(self) -> None:
        plain = dict(row("task", turns=2), initial_prompt_tokens=40, initial_cached_prompt_tokens=20)
        good = dict(plain, session_prompts=[[[40, 20], [60, 30]]])
        invalid = (None, [], [[], [[40, 20], [60, 30]]], [[40, 20], [60, 30]], [[[100, 50]]],
                   [[[40, True], [60, 49]]], [[[40, 20], [60, 29]]], [[[40, 20], [61, 30]]],
                   [[[40, 20], [60, 30, 0]]], [[[40, 20], [-1, 30]]], [[[40, 20]], [[60, 30]]],
                   [[[50, 30], [50, 20]]], [[[40, 20], [60, 30.0]]])
        for bad in [plain, *(dict(plain, session_prompts=v) for v in invalid),
                    dict(row("task", turns=2), session_prompts=[[[20, 30], [80, 20]]])]:
            with self.subTest(bad=bad), self.assertRaises((TypeError, ValueError)):
                compare_results({"baseline": [good], "candidate": [bad]})

    def test_brief_explains_cache_delta_and_promotes_task_diagnostics_only_in_strict_mode(self) -> None:
        def run(name, prompt, read):
            return dict(row(name, turns=2, prompt_tokens=prompt, cached_prompt_tokens=read, cost_usd=0),
                        initial_prompt_tokens=1261, initial_cached_prompt_tokens=0,
                        elapsed_seconds=2.5, tools=["PRIVATE_COMMAND"])

        data = {
            "baseline": [run("PRIVATE_A", 2912, 1152), run("PRIVATE_B", 2912, 1152)],
            "candidate": [run("PRIVATE_B", 2637, 1152), run("PRIVATE_A", 2637, 0)],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.json"
            path.write_text(json.dumps(data))
            for options, verdict, label in [([], 0, "Diagnostics"), (["--strict-tasks"], 1, "Flags")]:
                output = io.StringIO()
                with self.subTest(options=options), contextlib.redirect_stdout(output):
                    self.assertEqual(main(["--brief", "--zero-cost-unknown", "--input", str(path), *options]), verdict)
                text = output.getvalue()
                self.assertIn("passed 2/2 -> 2/2; turns 4 -> 4; calls 2 -> 2; seconds 5.0 -> 5.0", text)
                self.assertIn("USD unknown (0/2 priced)", text)
                self.assertIn("prompt -550; reads -1152; uncached 3520 -> 4122 (+602)", text)
                self.assertIn("initial +0/+0/+0; followup -550/-1152/+602", text)
                self.assertIn("fewer_cache_reads 1 (+877)", text)
                self.assertIn(f"{label}: task_uncached_prompt_regression (1, max +877)", text)
                self.assertNotIn("PRIVATE", text)

    def test_brief_preserves_lost_coverage_and_redacts_invalid_input(self) -> None:
        data = {"baseline": [row("PRIVATE_A"), row("PRIVATE_B", passed=False)],
                "candidate": [row("PRIVATE_A", passed=False), row("PRIVATE_B")]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "PRIVATE_PATH.json"
            path.write_text(json.dumps(data))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--brief", "--input", str(path)]), 1)
            text = output.getvalue()
            self.assertIn("FAIL: passed 1/2 -> 1/2", text)
            self.assertIn("accuracy_regression (lost 1)", text)
            self.assertIn("USD 0.02 -> 0.02", text)
            for absent in ("PRIVATE", "seconds", "calls", "followup"):
                self.assertNotIn(absent, text)
            data["candidate"][0]["turns"] = -1
            path.write_text(json.dumps(data))
            for file in (path, path.with_suffix(".missing")):
                error = io.StringIO()
                with contextlib.redirect_stderr(error):
                    self.assertEqual(main(["--brief", "--input", str(file)]), 2)
                self.assertNotIn("PRIVATE", error.getvalue())

    def test_separates_initial_and_followup_cache_deltas_without_changing_flags(self) -> None:
        data = {
            "baseline": [row("traceback", prompt_tokens=3705, cached_prompt_tokens=1152),
                         row("startup", prompt_tokens=200, cached_prompt_tokens=80)],
            "candidate": [row("startup", prompt_tokens=160, cached_prompt_tokens=70),
                          row("traceback", prompt_tokens=2720, cached_prompt_tokens=0)],
        }
        original = compare_results(data, strict_tasks=True)
        for side in data.values():
            for item in side:
                if item["task_id"] == "traceback":
                    item.update(initial_prompt_tokens=1261, initial_cached_prompt_tokens=0)
                else:
                    item.update(initial_prompt_tokens=item["prompt_tokens"] - 60,
                                initial_cached_prompt_tokens=item["cached_prompt_tokens"] - 30)
        full = compare_results(data, strict_tasks=True)
        compact = compare_results(data, compact=True, strict_tasks=True)
        self.assertEqual(full["flags"], original["flags"])
        self.assertFalse(compact["passed"])
        self.assertNotIn("traceback", json.dumps(compact))
        phases = compact["comparison"]["prompt_delta_by_phase"]
        self.assertEqual(phases, full["comparison"]["prompt_delta_by_phase"])
        self.assertEqual(phases["initial"], {
            "prompt_tokens": -40, "cached_prompt_tokens": -10, "uncached_prompt_tokens": -30,
        })
        self.assertEqual(phases["followup"], {
            "prompt_tokens": -985, "cached_prompt_tokens": -1152, "uncached_prompt_tokens": 167,
        })
        self.assertEqual(full["tasks"]["traceback"]["delta"]["prompt_by_phase"]["initial"]["prompt_tokens"], 0)
        for key in phases["initial"]:
            self.assertEqual(phases["initial"][key] + phases["followup"][key],
                             original["candidate"][key] - original["baseline"][key])

    def test_rejects_partial_or_impossible_initial_prompt_counts(self) -> None:
        good = dict(row("a"), initial_prompt_tokens=40, initial_cached_prompt_tokens=20)
        for bad in (
            row("a"), dict(row("a"), initial_prompt_tokens=40), dict(good, initial_prompt_tokens=True),
            dict(good, initial_cached_prompt_tokens=41), dict(good, initial_prompt_tokens=99),
            dict(good, initial_prompt_tokens=80, initial_cached_prompt_tokens=60), dict(good, turns=1),
        ):
            with self.subTest(bad=bad), self.assertRaises((ValueError, TypeError)):
                compare_results({"baseline": [good], "candidate": [bad]})

    def test_compact_cli_keeps_regression_signals_without_identifying_tasks(self) -> None:
        before = [row("saved", turns=5), row("extra", turns=1), row("other", turns=1)]
        after = [row("extra", turns=3), row("other", turns=2), row("saved", turns=1)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.json"
            for passed, details in (
                (True, {"code": "task_turn_regression", "task_count": 2, "max_turn_delta": 2}),
                (False, {"code": "accuracy_regression", "lost_task_count": 1}),
            ):
                after[0]["passed"] = passed
                data = {"baseline": before, "candidate": after}
                path.write_text(json.dumps(data), encoding="utf-8")
                output = io.StringIO()
                with self.subTest(passed=passed), contextlib.redirect_stdout(output):
                    self.assertEqual(main(["--input", str(path), "--compact"]), 1)
                    compact = json.loads(output.getvalue())
                    full = compare_results(data)
                    for key in ("baseline", "candidate", "comparison", "passed"):
                        self.assertEqual(compact[key], full[key])
                    self.assertEqual(len(compact["flags"]), 1)
                    for key, value in details.items():
                        self.assertEqual(compact["flags"][0][key], value)
                    self.assertNotIn("tasks", compact)
                    self.assertNotIn('"extra"', output.getvalue())

    def test_flags_token_growth_even_when_turn_count_is_flat(self) -> None:
        report = compare_results({
            "baseline": [row("a", prompt_tokens=100)],
            "candidate": [row("a", prompt_tokens=140)],
        })
        self.assertEqual(report["flags"], [{"code": "token_regression", "token_delta": 40}])

    def test_strict_cli_finds_redistributed_work_without_disclosing_task_names(self) -> None:
        data = {
            "baseline": [
                dict(row("savings", prompt_tokens=900), elapsed_seconds=5.5, tool_calls=5),
                dict(row("private-case"), elapsed_seconds=1.1, tools=["read"]),
            ],
            "candidate": [
                dict(row("private-case", prompt_tokens=140, cached_prompt_tokens=10),
                     elapsed_seconds=1.3, tools=["read", "read"]),
                dict(row("savings"), elapsed_seconds=1.0, tool_calls=1),
            ],
        }
        default = compare_results(data)
        self.assertTrue(default["passed"])
        self.assertLess(default["comparison"]["uncached_prompt_token_delta"], 0)
        strict = compare_results(data, strict_tasks=True)
        self.assertFalse(strict["passed"])
        self.assertEqual(default["diagnostics"], strict["flags"])
        self.assertEqual(strict["flags"], [
            {"code": "task_token_regression", "token_deltas": {"private-case": 40}},
            {"code": "task_uncached_prompt_regression", "uncached_prompt_token_deltas": {"private-case": 80}},
            {"code": "task_latency_regression", "elapsed_seconds_deltas": {"private-case": 0.2}},
            {"code": "task_tool_call_regression", "tool_call_deltas": {"private-case": 1}},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paired.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(["--input", str(path), "--compact", "--strict-tasks", "--zero-cost-unknown"])
        self.assertEqual(code, 1)
        self.assertNotIn("private-case", output.getvalue())
        self.assertNotIn("savings", output.getvalue())
        flags = json.loads(output.getvalue())["flags"]
        self.assertEqual([f["code"] for f in flags], [f["code"] for f in strict["flags"]])
        self.assertEqual(flags[1]["max_uncached_prompt_token_delta"], 80)
        self.assertEqual(flags[2]["max_elapsed_seconds_delta"], 0.2)

    def test_cache_regression_uses_absolute_non_reads_and_avoids_duplicate_total_flags(self) -> None:
        data = {
            "baseline": [row("lookup", prompt_tokens=1000, cached_prompt_tokens=800)],
            "candidate": [row("lookup", prompt_tokens=300, cached_prompt_tokens=150)],
        }
        report = compare_results(data, strict_tasks=True)
        self.assertTrue(report["passed"])
        self.assertNotIn("uncached_increases", report["comparison"])
        data["candidate"] = [row("lookup", prompt_tokens=300, cached_prompt_tokens=10)]
        report = compare_results(data, compact=True, strict_tasks=True)
        self.assertEqual(report["flags"], [
            {"code": "task_uncached_prompt_regression", "task_count": 1, "max_uncached_prompt_token_delta": 90},
        ])
        data["candidate"] = [row("lookup", prompt_tokens=1500, cached_prompt_tokens=1300)]
        report = compare_results(data, strict_tasks=True)
        self.assertEqual(report["flags"], [{"code": "token_regression", "token_delta": 500}])

    def test_compact_explains_uncached_increases_even_when_the_total_falls(self) -> None:
        data = {
            "baseline": [
                row("private-batch", prompt_tokens=3130, cached_prompt_tokens=1408),
                row("private-reverse", prompt_tokens=3134, cached_prompt_tokens=1408),
                row("larger"), row("mixed"), row("saved", prompt_tokens=2000),
            ],
            "candidate": [
                row("saved"), row("mixed", prompt_tokens=140, cached_prompt_tokens=10),
                row("larger", prompt_tokens=140, cached_prompt_tokens=60),
                row("private-reverse", prompt_tokens=3020, cached_prompt_tokens=0),
                row("private-batch", prompt_tokens=3016, cached_prompt_tokens=1280),
            ],
        }
        compact = compare_results(data, compact=True, strict_tasks=True)
        self.assertFalse(compact["passed"])
        self.assertNotIn("private-", json.dumps(compact))
        self.assertLess(compact["comparison"]["uncached_prompt_token_delta"], 0)
        self.assertEqual(compact["comparison"]["uncached_increases"], {
            "fewer_cache_reads": {"task_count": 2, "extra_tokens": 1308},
            "prompt_growth": {"task_count": 1, "extra_tokens": 30},
            "both": {"task_count": 1, "extra_tokens": 80},
        })
        full = compare_results(data)
        self.assertEqual(full["comparison"], compact["comparison"])
        self.assertTrue(full["passed"])
        task = full["tasks"]["private-batch"]
        self.assertEqual(task["candidate"]["cached_prompt_tokens"], 1280)
        self.assertEqual(task["delta"]["prompt_tokens"], -114)
        self.assertEqual(task["delta"]["cached_prompt_tokens"], -128)
        self.assertEqual(task["delta"]["uncached_prompt_tokens"], 14)

    def test_coverage_loss_takes_precedence_over_efficiency_diagnostics(self) -> None:
        report = compare_results({
            "baseline": [row("lost"), row("new", passed=False, prompt_tokens=200)],
            "candidate": [row("new"), row("lost", passed=False, prompt_tokens=200)],
        }, strict_tasks=True)
        self.assertEqual([flag["code"] for flag in report["flags"]], ["accuracy_regression"])
        self.assertNotIn("diagnostics", report)
        self.assertNotIn("uncached_increases", report["comparison"])

    def test_compares_runtime_tool_lists_and_elapsed_time(self) -> None:
        report = compare_results({
            "baseline": [dict(row("a"), elapsed_seconds=0.1, tools=["read"])],
            "candidate": [dict(row("a"), elapsed_seconds=0.3, tool_calls=2)],
        })
        self.assertEqual(report["candidate"]["total_tool_calls"], 2)
        self.assertEqual(report["baseline"]["total_elapsed_seconds"], 0.1)
        self.assertEqual(report["tasks"]["a"]["delta"]["elapsed_seconds"], 0.2)
        self.assertEqual(report["tasks"]["a"]["delta"]["tool_calls"], 1)
        self.assertEqual([flag["code"] for flag in report["flags"]],
                         ["latency_regression", "tool_call_regression"])
        self.assertFalse(report["passed"])

    def test_missing_invalid_or_conflicting_measurements_are_not_zeroes(self) -> None:
        for extra in ({"elapsed_seconds": 0}, {"elapsed_seconds": float("nan")},
                      {"tools": ["read"], "tool_calls": 2}, {"tool_calls": True},
                      {"tools": "read"}, {"tool_calls": -1}):
            with self.subTest(extra=extra), self.assertRaises((TypeError, ValueError)):
                compare_results({"baseline": [row("a")], "candidate": [dict(row("a"), **extra)]})

    def test_summarizes_tokens_cost_and_weighted_cache_rate(self) -> None:
        report = compare_results(
            {
                "baseline": [
                    row("a", prompt_tokens=100, cached_prompt_tokens=50),
                    row("b", prompt_tokens=300, cached_prompt_tokens=150),
                ],
                "candidate": [
                    row("a", prompt_tokens=100, cached_prompt_tokens=100),
                    row("b", prompt_tokens=300, cached_prompt_tokens=0),
                ],
            }
        )

        self.assertTrue(report["passed"])
        candidate = report["candidate"]
        self.assertEqual(candidate["total_tokens"], 440)
        self.assertEqual(candidate["total_turns"], 6)
        self.assertEqual(candidate["total_cost_usd"], 0.02)
        self.assertEqual(candidate["prompt_cache_hit_rate"], 0.25)
        self.assertEqual(candidate["uncached_prompt_tokens"], 300)
        self.assertEqual(report["comparison"]["uncached_prompt_token_delta"], 100)
        self.assertEqual(report["tasks"]["a"]["delta"]["uncached_prompt_tokens"], -50)
        self.assertEqual(report["tasks"]["a"]["candidate"]["total_tokens"], 120)

    def test_flags_more_turns_when_accuracy_is_maintained(self) -> None:
        report = compare_results(
            {
                "baseline": [row("a", turns=2), row("b", passed=False, turns=2)],
                "candidate": [row("a", turns=3), row("b", passed=False, turns=2)],
            }
        )

        self.assertFalse(report["passed"])
        self.assertTrue(report["comparison"]["accuracy_maintained"])
        self.assertTrue(report["comparison"]["turns_increased"])
        self.assertEqual(
            [flag["code"] for flag in report["flags"]], ["turn_count_regression"]
        )

    def test_savings_cannot_hide_extra_turns_on_other_tasks(self) -> None:
        for faster_turns in (1, 2):
            with self.subTest(faster_turns=faster_turns):
                report = compare_results({
                    "baseline": [row("a", turns=5), row("b", turns=1), row("c", turns=1)],
                    "candidate": [row("c", turns=3), row("b", turns=2), row("a", turns=faster_turns)],
                })
                self.assertFalse(report["passed"])
                self.assertFalse(report["comparison"]["turns_increased"])
                self.assertEqual(report["flags"], [
                    {"code": "task_turn_regression", "turn_deltas": {"b": 1, "c": 2}}
                ])

    def test_partial_pricing_preserves_known_pairs_without_implying_a_total(self) -> None:
        missing = row("b")
        del missing["cost_usd"]
        report = compare_results({
            "baseline": [row("a", cost_usd=0), missing, row("c")],
            "candidate": [dict(row("c"), cost_usd=None), row("a", cost_usd=0.02), row("b")],
        })
        self.assertTrue(report["passed"])
        for arm in ("baseline", "candidate"):
            self.assertEqual(report[arm]["priced_tasks"], 2)
            self.assertIsNone(report[arm]["total_cost_usd"])
        self.assertEqual(report["tasks"]["a"]["delta"]["total_cost_usd"], 0.02)
        self.assertIsNone(report["tasks"]["b"]["baseline"]["total_cost_usd"])
        self.assertIsNone(report["tasks"]["c"]["candidate"]["total_cost_usd"])
        for task in ("b", "c"):
            self.assertIsNone(report["tasks"][task]["delta"]["total_cost_usd"])

    def test_zero_placeholder_mode_is_explicit_and_preserves_regression_exit(self) -> None:
        data = {
            "baseline": [row("a", cost_usd=0, turns=1), row("b", turns=3)],
            "candidate": [dict(row("a", turns=2), cost_usd="0.00"), row("b", turns=1)],
        }
        self.assertEqual(compare_results(data)["candidate"]["total_cost_usd"], 0.01)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "runs.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(["--input", str(path), "--zero-cost-unknown"])
        self.assertEqual(code, 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report["flags"][0]["code"], "task_turn_regression")
        self.assertIsNone(report["candidate"]["total_cost_usd"])
        self.assertEqual(report["baseline"]["priced_tasks"], 1)
        self.assertIsNone(report["tasks"]["a"]["delta"]["total_cost_usd"])
        self.assertEqual(report["tasks"]["b"]["delta"]["total_cost_usd"], 0.0)

    def test_invalid_costs_are_not_unavailable_prices(self) -> None:
        for cost in (False, -1, "unknown", "NaN", "Infinity", "1e400"):
            with self.subTest(cost=cost), self.assertRaises((ValueError, TypeError)):
                compare_results({
                    "baseline": [row("a")], "candidate": [dict(row("a"), cost_usd=cost)]
                }, zero_cost_unknown=True)

    def test_flags_accuracy_loss_even_when_other_task_improves(self) -> None:
        report = compare_results(
            {
                "baseline": [row("a", passed=True), row("b", passed=False)],
                "candidate": [row("a", passed=False), row("b", passed=True)],
            }
        )

        self.assertFalse(report["passed"])
        self.assertFalse(report["comparison"]["accuracy_maintained"])
        self.assertEqual(report["flags"][0]["code"], "accuracy_regression")
        self.assertEqual(report["flags"][0]["lost_tasks"], ["a"])

    def test_rejects_mismatched_task_sets(self) -> None:
        with self.assertRaisesRegex(ValueError, "task_id sets must match"):
            compare_results({"baseline": [row("a")], "candidate": [row("b")]})

    def test_rejects_cache_hits_above_prompt_tokens(self) -> None:
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            compare_results(
                {
                    "baseline": [row("a", cached_prompt_tokens=101)],
                    "candidate": [row("a")],
                }
            )

    def test_cli_flags_turn_growth_and_emits_per_task_metrics(self) -> None:
        comparison = {
            "baseline": [row("a", turns=2)],
            "candidate": [row("a", turns=3)],
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "results.json"
            path.write_text(json.dumps(comparison), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = main(["--input", str(path)])

        self.assertEqual(exit_code, 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report["flags"][0]["code"], "turn_count_regression")
        self.assertEqual(report["tasks"]["a"]["candidate"]["total_tokens"], 120)


if __name__ == "__main__":
    unittest.main()
