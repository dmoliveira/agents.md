from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from scripts.evaluate_efficiency import compare_results, main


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

    def test_flags_accuracy_loss_even_when_other_task_improves(self) -> None:
        report = compare_results(
            {
                "baseline": [row("a", passed=True), row("b", passed=False)],
                "candidate": [row("a", passed=False), row("b", passed=True)],
            }
        )

        self.assertFalse(report["passed"])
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
