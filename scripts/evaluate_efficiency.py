"""Compare matched agent task runs for accuracy and execution efficiency."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from itertools import islice, zip_longest
from pathlib import Path
from typing import Any

OPTIONAL_METRICS = ("elapsed_seconds", "tool_calls")
INITIAL_COUNTS = ("initial_prompt_tokens", "initial_cached_prompt_tokens")
# Task field -> (delta label, regression code). Cache reads can vary even
# between identical requests, so compare absolute non-read input, not hit rate.
TASK_METRICS = {
    "turns": ("turn", "task_turn_regression"),
    "total_tokens": ("token", "task_token_regression"),
    "uncached_prompt_tokens": ("uncached_prompt_token", "task_uncached_prompt_regression"),
    "elapsed_seconds": ("elapsed_seconds", "task_latency_regression"),
    "tool_calls": ("tool_call", "task_tool_call_regression"),
}


def _non_negative_int(value: Any, field: str, task_id: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{task_id}: {field} must be an integer")
    if value < 0:
        raise ValueError(f"{task_id}: {field} must be a non-negative integer")
    return value


def _cost(value: Any, task_id: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"{task_id}: cost_usd must be a number")
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(
            f"{task_id}: cost_usd must be a non-negative number"
        ) from error
    if not result.is_finite() or result < 0:
        raise ValueError(f"{task_id}: cost_usd must be a non-negative number")
    if not math.isfinite(result):
        raise ValueError(f"{task_id}: cost_usd must be finite")
    return result


def _session_prompts(sessions: Any, row: dict[str, Any], task_id: str) -> None:
    """Validate ordered [prompt, read] counters without storing transcript data."""
    if not isinstance(sessions, list) or not sessions:
        raise ValueError(f"{task_id}: session_prompts must be a non-empty list")
    turns = prompt = reads = first = first_reads = 0
    for session in sessions:
        if not isinstance(session, list) or not session:
            raise ValueError(f"{task_id}: each session needs at least one request")
        for index, pair in enumerate(session):
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError(f"{task_id}: each request needs [prompt_tokens, cached_prompt_tokens]")
            size, cached = (_non_negative_int(value, "session_prompts", task_id) for value in pair)
            if cached > size:
                raise ValueError(f"{task_id}: request cache reads exceed prompt tokens")
            turns += 1
            prompt += size
            reads += cached
            if index == 0:
                first += size
                first_reads += cached
    if (turns, prompt, reads) != (row["turns"], row["prompt_tokens"], row["cached_prompt_tokens"]):
        raise ValueError(f"{task_id}: session_prompts disagree with task totals")
    if "initial_prompt_tokens" in row and (first, first_reads) != tuple(row[key] for key in INITIAL_COUNTS):
        raise ValueError(f"{task_id}: session_prompts disagree with initial request counts")
    row.update(session_prompts=sessions, initial_prompt_tokens=first, initial_cached_prompt_tokens=first_reads)


def _parse_runs(rows: Any, label: str, *, zero_cost_unknown: bool) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list):
        raise TypeError(f"{label} must be a list of task results")
    if not rows:
        raise ValueError(f"{label} must be a non-empty list of task results")

    parsed: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise TypeError(f"{label}[{index}] must be an object")
        task_id = row.get("task_id")
        if not isinstance(task_id, str):
            raise TypeError(f"{label}[{index}].task_id must be a string")
        if not task_id.strip():
            raise ValueError(f"{label}[{index}].task_id must be a non-empty string")
        if task_id in parsed:
            raise ValueError(f"{label}: duplicate task_id {task_id!r}")

        passed = row.get("passed")
        if not isinstance(passed, bool):
            raise TypeError(f"{task_id}: passed must be a boolean")
        turns = row.get("turns")
        if isinstance(turns, bool) or not isinstance(turns, int):
            raise TypeError(f"{task_id}: turns must be an integer")
        if turns < 1:
            raise ValueError(f"{task_id}: turns must be a positive integer")

        prompt_tokens = _non_negative_int(
            row.get("prompt_tokens"), "prompt_tokens", task_id
        )
        completion_tokens = _non_negative_int(
            row.get("completion_tokens"), "completion_tokens", task_id
        )
        cached_prompt_tokens = _non_negative_int(
            row.get("cached_prompt_tokens"), "cached_prompt_tokens", task_id
        )
        if cached_prompt_tokens > prompt_tokens:
            raise ValueError(
                f"{task_id}: cached_prompt_tokens cannot exceed prompt_tokens"
            )

        cost = _cost(row.get("cost_usd"), task_id)
        parsed[task_id] = {
            "passed": passed,
            "turns": turns,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "uncached_prompt_tokens": prompt_tokens - cached_prompt_tokens,
            "cached_prompt_tokens": cached_prompt_tokens,
            "cost_usd": None if zero_cost_unknown and cost == 0 else cost,
        }
        if any(key in row for key in INITIAL_COUNTS):
            first, reads = (_non_negative_int(row.get(key), key, task_id) for key in INITIAL_COUNTS)
            later, later_reads = prompt_tokens - first, cached_prompt_tokens - reads
            if reads > first or not 0 <= later_reads <= later or (turns == 1 and later):
                raise ValueError(f"{task_id}: initial request counts disagree with prompt totals")
            parsed[task_id].update(initial_prompt_tokens=first, initial_cached_prompt_tokens=reads)
        if "session_prompts" in row:
            _session_prompts(row["session_prompts"], parsed[task_id], task_id)
        if "user_turn_steps" in row:
            steps = row["user_turn_steps"]
            if len(row.get("session_prompts", [])) != 1:
                raise ValueError(f"{task_id}: user_turn_steps requires exactly one session")
            if not isinstance(steps, list) or any(type(n) is not int or n < 1 for n in steps) or sum(steps) != turns:
                raise ValueError(f"{task_id}: user_turn_steps must be positive integers summing to turns")
            parsed[task_id]["user_turn_steps"] = steps
        if "elapsed_seconds" in row:
            seconds = row["elapsed_seconds"]
            if type(seconds) not in (float, int) or seconds < 0 or not math.isfinite(seconds):
                raise ValueError(f"{task_id}: elapsed_seconds must be finite and non-negative")
            parsed[task_id]["elapsed_seconds"] = seconds
        if "tool_calls" in row:
            parsed[task_id]["tool_calls"] = _non_negative_int(
                row["tool_calls"], "tool_calls", task_id
            )
        if "tools" in row:
            tools = row["tools"]
            if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
                raise TypeError(f"{task_id}: tools must be a list of tool names")
            if parsed[task_id].get("tool_calls", len(tools)) != len(tools):
                raise ValueError(f"{task_id}: tool_calls disagrees with tools")
            parsed[task_id]["tool_calls"] = len(tools)
    return parsed


def _summarize(rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    task_count = len(rows)
    passed_tasks = sum(row["passed"] for row in rows.values())
    total_turns = sum(row["turns"] for row in rows.values())
    prompt_tokens = sum(row["prompt_tokens"] for row in rows.values())
    cached_prompt_tokens = sum(row["cached_prompt_tokens"] for row in rows.values())
    completion_tokens = sum(row["completion_tokens"] for row in rows.values())
    costs = [row["cost_usd"] for row in rows.values() if row["cost_usd"] is not None]
    return {
        "task_count": task_count,
        "passed_tasks": passed_tasks,
        "accuracy": round(passed_tasks / task_count, 6),
        "total_turns": total_turns,
        "mean_turns": round(total_turns / task_count, 3),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "priced_tasks": len(costs),
        "total_cost_usd": float(sum(costs)) if len(costs) == task_count else None,
        "cached_prompt_tokens": cached_prompt_tokens,
        "uncached_prompt_tokens": prompt_tokens - cached_prompt_tokens,
        "prompt_cache_hit_rate": (
            round(cached_prompt_tokens / prompt_tokens, 6) if prompt_tokens else None
        ),
    }


def _task_summary(row: dict[str, Any]) -> dict[str, Any]:
    prompt_tokens = row["prompt_tokens"]
    cached_prompt_tokens = row["cached_prompt_tokens"]
    return {
        "passed": row["passed"],
        **{key: row[key] for key in TASK_METRICS if key in row},
        "prompt_tokens": prompt_tokens,
        "cached_prompt_tokens": cached_prompt_tokens,
        "completion_tokens": row["completion_tokens"],
        "total_cost_usd": float(row["cost_usd"]) if row["cost_usd"] is not None else None,
        "prompt_cache_hit_rate": (
            round(cached_prompt_tokens / prompt_tokens, 6) if prompt_tokens else None
        ),
    }


def _phase_deltas(before: dict, after: dict) -> dict[str, dict[str, int]]:
    """Partition the existing input delta, including writes in uncached input."""
    initial = {
        key: after[f"initial_{key}"] - before[f"initial_{key}"]
        for key in ("prompt_tokens", "cached_prompt_tokens")
    }
    initial["uncached_prompt_tokens"] = initial["prompt_tokens"] - initial["cached_prompt_tokens"]
    followup = {key: after[key] - before[key] - delta for key, delta in initial.items()}
    return {"initial": initial, "followup": followup}


def _followup_positions(before: dict, after: dict) -> Iterator[tuple[str, list | None, list | None]]:
    """Match step ordinals within each user message, never across worker sessions."""
    left, right = before["session_prompts"], after["session_prompts"]
    if len(left) != 1 or len(right) != 1:
        for session in left:
            for pair in islice(session, 1, None):
                yield "multi_session", pair, None
        for session in right:
            for pair in islice(session, 1, None):
                yield "multi_session", None, pair
        return

    # The runner omits the boundary list for a single user message.
    sizes = zip_longest(before.get("user_turn_steps", [before["turns"]]),
                        after.get("user_turn_steps", [after["turns"]]), fillvalue=0)
    baseline, candidate = iter(left[0]), iter(right[0])
    for message, (n, m) in enumerate(sizes):
        pairs = zip_longest(islice(baseline, n), islice(candidate, m))
        for step, (a, b) in enumerate(pairs):
            if message == step == 0:
                continue  # Already counted in the initial phase.
            matched = a is not None and b is not None
            if step == 0:
                yield "resumed" if matched else "extra_resume", a, b
            else:
                yield "paired" if matched else "extra", a, b


def _followup_deltas(before: dict, after: dict) -> dict[str, Counter]:
    groups: dict[str, Counter] = {}
    for group, a, b in _followup_positions(before, after):
        if group not in groups:
            groups[group] = Counter()
        counts = groups[group]
        if group in ("paired", "resumed"):
            counts["lost_read_positions"] += a[1] > 0 and b[1] == 0
            counts["gained_read_positions"] += a[1] == 0 and b[1] > 0
        for arm, pair, sign in (("baseline", a, -1), ("candidate", b, 1)):
            counts[f"{arm}_requests"] += int(pair is not None)
            counts[f"{arm}_with_reads"] += int(pair is not None and pair[1] > 0)
            if pair is not None:
                prompt, reads = pair
                counts["prompt_tokens"] += sign * prompt
                counts["cached_prompt_tokens"] += sign * reads
                counts["uncached_prompt_tokens"] += sign * (prompt - reads)
    return groups


def _order_summary(deltas: dict[str, dict[str, int | float]]) -> dict[str, Any]:
    """Pair reversed trials by their full task stem, never by position in a run."""
    first: dict[str, dict] = {}
    second: dict[str, dict] = {}
    orders = {"baseline-first": first, "candidate-first": second}
    for task_id, delta in deltas.items():
        task, _, order = task_id.rpartition(":")
        if not task.strip() or order not in orders:
            raise ValueError("--by-order requires :baseline-first or :candidate-first on every task_id")
        orders[order][task] = delta
    if first.keys() != second.keys():
        raise ValueError("--by-order requires both orders for each task")
    metrics = next(iter(first.values())).keys()
    totals = {
        name: {key: round(sum(row[key] for row in group.values()), 9) for key in metrics}
        for name, group in orders.items()
    }
    reversals = {
        key: sum(first[task][key] * second[task][key] < 0 for task in first)
        for key in metrics
    }
    return {"pairs": len(first), **totals, "opposite_signs": reversals}


def compare_results(
    data: Any, *, zero_cost_unknown: bool = False, compact: bool = False, strict_tasks: bool = False,
    by_order: bool = False,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise TypeError("input must be a JSON object with baseline and candidate lists")
    baseline = _parse_runs(data.get("baseline"), "baseline", zero_cost_unknown=zero_cost_unknown)
    candidate = _parse_runs(data.get("candidate"), "candidate", zero_cost_unknown=zero_cost_unknown)
    if baseline.keys() != candidate.keys():
        missing_candidate = sorted(baseline.keys() - candidate.keys())
        missing_baseline = sorted(candidate.keys() - baseline.keys())
        raise ValueError(
            "baseline and candidate task_id sets must match "
            f"(missing candidate: {missing_candidate}; missing baseline: {missing_baseline})"
        )

    baseline_summary = _summarize(baseline)
    candidate_summary = _summarize(candidate)
    lost_tasks = [
        task_id
        for task_id in baseline
        if baseline[task_id]["passed"] and not candidate[task_id]["passed"]
    ]
    accuracy_maintained = not lost_tasks
    turns_increased = candidate_summary["total_turns"] > baseline_summary["total_turns"]
    flags: list[dict[str, Any]] = []
    if lost_tasks:
        losses = (
            {"lost_task_count": len(lost_tasks)}
            if compact else {"lost_tasks": sorted(lost_tasks)}
        )
        flags.append(
            {
                "code": "accuracy_regression",
                "message": "Candidate accuracy lost baseline coverage.",
                **losses,
            }
        )
    if accuracy_maintained and turns_increased:
        flags.append(
            {
                "code": "turn_count_regression",
                "message": (
                    "Candidate used more turns while maintaining or improving accuracy."
                ),
                "turn_delta": (
                    candidate_summary["total_turns"] - baseline_summary["total_turns"]
                ),
            }
        )

    token_delta = candidate_summary["total_tokens"] - baseline_summary["total_tokens"]
    if accuracy_maintained and token_delta > 0:
        flags.append({"code": "token_regression", "token_delta": token_delta})
    comparison = {
        "accuracy_maintained": accuracy_maintained,
        "turns_increased": turns_increased,
        "tokens_increased": token_delta > 0,
        "uncached_prompt_token_delta": (
            candidate_summary["uncached_prompt_tokens"] - baseline_summary["uncached_prompt_tokens"]
        ),
    }
    phases = any("initial_prompt_tokens" in row for run in (baseline, candidate) for row in run.values())
    if phases:
        for run, summary in ((baseline, baseline_summary), (candidate, candidate_summary)):
            if not all("initial_prompt_tokens" in row for row in run.values()):
                raise ValueError("initial request counts must be measured on every task in both runs")
            for key in INITIAL_COUNTS:
                summary[key] = sum(row[key] for row in run.values())
        comparison["prompt_delta_by_phase"] = _phase_deltas(baseline_summary, candidate_summary)
    measured = "session_prompts" in next(iter(baseline.values()))
    if any(("session_prompts" in row) != measured for run in (baseline, candidate) for row in run.values()):
        raise ValueError("session_prompts must be measured on every task in both runs")
    followups: dict[str, Counter] = {}
    for metric in OPTIONAL_METRICS:
        if not any(metric in row for run in (baseline, candidate) for row in run.values()):
            continue
        key = f"total_{metric}"
        for run, summary in ((baseline, baseline_summary), (candidate, candidate_summary)):
            if not all(metric in row for row in run.values()):
                raise ValueError(f"{metric} must be measured on every task in both runs")
            summary[key] = round(sum(row[metric] for row in run.values()), 9)
        delta = round(candidate_summary[key] - baseline_summary[key], 9)
        comparison[f"{metric}_increased"] = delta > 0
        if accuracy_maintained and delta > 0:
            flags.append({
                "code": "latency_regression" if metric == "elapsed_seconds" else "tool_call_regression",
                f"{metric}_delta": delta,
            })

    # Avoid duplicating aggregate flags. Non-read input has no aggregate
    # flag, so always expose individual increases regardless of the sum.
    monitored = {
        "turns": not turns_increased,
        "total_tokens": token_delta <= 0,
        "uncached_prompt_tokens": True,
        **{key: comparison.get(f"{key}_increased") is False for key in OPTIONAL_METRICS},
    }
    increases: dict[str, dict[str, int | float]] = {
        key: {} for key, enabled in monitored.items() if enabled and accuracy_maintained
    }
    task_results: dict[str, Any] = {}
    order_deltas = {}
    uncached_increases: dict[str, dict[str, int]] = {}
    task_ids = baseline if compact else sorted(baseline)
    for task_id in task_ids:
        deltas = {
            key: round(candidate[task_id][key] - baseline[task_id][key], 9)
            for key in TASK_METRICS if key in baseline[task_id]
        }
        # Uncached delta = prompt delta - cache-read delta. Group only increases
        # so savings on other tasks cannot obscure the direction of either term.
        for key in ("prompt_tokens", "cached_prompt_tokens"):
            deltas[key] = candidate[task_id][key] - baseline[task_id][key]
        if by_order:
            # Full reports add nested follow-up diagnostics below.
            order_deltas[task_id] = deltas.copy()
        if accuracy_maintained and deltas["uncached_prompt_tokens"] > 0:
            if deltas["prompt_tokens"] <= 0:
                source = "fewer_cache_reads"
            elif deltas["cached_prompt_tokens"] >= 0:
                source = "prompt_growth"
            else:
                source = "both"
            group = uncached_increases.setdefault(source, {"task_count": 0, "extra_tokens": 0})
            group["task_count"] += 1
            group["extra_tokens"] += deltas["uncached_prompt_tokens"]
        for key, higher in increases.items():
            if deltas[key] > 0:
                higher[task_id] = deltas[key]
        if measured:
            positions = _followup_deltas(baseline[task_id], candidate[task_id])
            for group, counts in positions.items():
                # Counter addition would discard zero and negative token deltas.
                followups.setdefault(group, Counter()).update(counts)
            if positions and not compact:
                deltas["followups"] = positions
        if compact:
            continue
        baseline_task = _task_summary(baseline[task_id])
        candidate_task = _task_summary(candidate[task_id])
        baseline_cache_rate = baseline_task["prompt_cache_hit_rate"]
        candidate_cache_rate = candidate_task["prompt_cache_hit_rate"]
        baseline_cost = baseline[task_id]["cost_usd"]
        candidate_cost = candidate[task_id]["cost_usd"]
        task_results[task_id] = {
            "baseline": baseline_task,
            "candidate": candidate_task,
            "delta": {
                **deltas,
                "total_cost_usd": (
                    round(float(candidate_cost - baseline_cost), 8)
                    if baseline_cost is not None and candidate_cost is not None
                    else None
                ),
                "prompt_cache_hit_rate": (
                    candidate_cache_rate - baseline_cache_rate
                    if baseline_cache_rate is not None
                    and candidate_cache_rate is not None
                    else None
                ),
            },
        }

        if phases:
            task_results[task_id]["delta"]["prompt_by_phase"] = _phase_deltas(baseline[task_id], candidate[task_id])

    if by_order:
        comparison["by_order"] = _order_summary(order_deltas)
    if uncached_increases:
        comparison["uncached_increases"] = uncached_increases
    if followups:
        comparison["followups"] = followups
    diagnostics = []
    for key, higher in increases.items():
        if not higher:
            continue
        label, code = TASK_METRICS[key]
        details = (
            {"task_count": len(higher), f"max_{label}_delta": max(higher.values())}
            if compact else {f"{label}_deltas": higher}
        )
        destination = flags if strict_tasks or key == "turns" else diagnostics
        destination.append({"code": code, **details})

    return {
        "baseline": baseline_summary,
        "candidate": candidate_summary,
        **({} if compact else {"tasks": task_results}),
        "comparison": comparison,
        "flags": flags,
        **({"diagnostics": diagnostics} if diagnostics else {}),
        "passed": not flags,
    }


def brief_report(report: dict[str, Any]) -> str:
    """Format the compact verdict without reproducing task IDs or tool names."""
    before, after = report["baseline"], report["candidate"]
    comparison = report["comparison"]
    count = before["task_count"]

    def pair(key: str) -> str:
        return f"{before[key]} -> {after[key]}"

    def price(run: dict[str, Any]) -> str:
        if run["total_cost_usd"] is not None:
            return str(run["total_cost_usd"])
        return f"unknown ({run['priced_tasks']}/{count} priced)"

    def coverage(counts: dict, arm: str) -> str:
        n = counts[f"{arm}_requests"]
        return f"{counts[f'{arm}_with_reads']}/{n}" if n else "none"

    def signal(item: dict[str, Any]) -> str:
        code = item["code"]
        if "lost_task_count" in item:
            return f"{code} (lost {item['lost_task_count']})"
        if "task_count" in item:
            peak = next(value for key, value in item.items() if key.startswith("max_"))
            return f"{code} ({item['task_count']}, max {peak:+})"
        return code

    status = "PASS" if report["passed"] else "FAIL"
    summary = [
        f"{status}: passed {before['passed_tasks']}/{count} -> {after['passed_tasks']}/{count}",
        f"turns {pair('total_turns')}",
    ]
    for key, label in (("total_tool_calls", "calls"), ("total_elapsed_seconds", "seconds")):
        if key in before:
            summary.append(f"{label} {pair(key)}")
    pricing = price(before)
    if before["priced_tasks"] or after["priced_tasks"]:
        pricing += f" -> {price(after)}"
    summary.append(f"USD {pricing}")
    lines = [
        "; ".join(summary),
        (f"Tokens: {pair('total_tokens')}; prompt {after['prompt_tokens'] - before['prompt_tokens']:+}; "
         f"reads {after['cached_prompt_tokens'] - before['cached_prompt_tokens']:+}; "
         f"uncached {pair('uncached_prompt_tokens')} ({comparison['uncached_prompt_token_delta']:+})"),
    ]
    if phases := comparison.get("prompt_delta_by_phase"):
        lines.append("Delta (prompt/reads/uncached): " + "; ".join(
            f"{name} {row['prompt_tokens']:+}/{row['cached_prompt_tokens']:+}/{row['uncached_prompt_tokens']:+}"
            for name, row in phases.items()
        ))
    if followups := comparison.get("followups"):
        parts = []
        for group in ("paired", "resumed", "extra", "extra_resume", "multi_session"):
            if group not in followups:
                continue
            counts = followups[group]
            detail = f"{group} {coverage(counts, 'baseline')} -> {coverage(counts, 'candidate')}"
            lost, gained = counts.get("lost_read_positions"), counts.get("gained_read_positions")
            if lost and gained:
                detail += f" (lost {lost}, gained {gained})"
            parts.append(f"{detail} (reads {counts['cached_prompt_tokens']:+}, "
                         f"uncached {counts['uncached_prompt_tokens']:+})")
        lines.append("Follow-ups with reads: " + "; ".join(parts))
    if increases := comparison.get("uncached_increases"):
        lines.append("Uncached increases: " + "; ".join(
            f"{name} {group['task_count']} (+{group['extra_tokens']})" for name, group in sorted(increases.items())
        ))
    if order := comparison.get("by_order"):
        first, second = order["baseline-first"], order["candidate-first"]
        parts = []
        for key, label in (("turns", "turns"), ("tool_calls", "calls"), ("elapsed_seconds", "seconds"),
                           ("total_tokens", "tokens"), ("prompt_tokens", "prompt"),
                           ("cached_prompt_tokens", "reads"), ("uncached_prompt_tokens", "uncached")):
            if key in first:
                part = f"{label} {first[key]:+}/{second[key]:+}"
                if opposite := order["opposite_signs"][key]:
                    part += f" ({opposite} opposite)"
                parts.append(part)
        lines.append(f"Delta by order (baseline-first/candidate-first; pairs={order['pairs']}): " + "; ".join(parts))
    for key in ("flags", "diagnostics"):
        if report.get(key):
            lines.append(key.capitalize() + ": " + "; ".join(map(signal, report[key])))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", required=True, type=Path, help="comparison JSON file"
    )
    parser.add_argument(
        "--zero-cost-unknown", action="store_true",
        help="treat zero costs in both runs as unavailable provider pricing",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        "--compact", action="store_true",
        help="show totals and regression counts without per-task results or IDs",
    )
    output.add_argument(
        "--brief", action="store_true",
        help="show a short text verdict with signed cache deltas and regression counts",
    )
    parser.add_argument(
        "--strict-tasks", action="store_true",
        help="fail on per-task increases in tokens, uncached input, elapsed time or tool calls",
    )
    parser.add_argument(
        "--by-order", action="store_true",
        help="compare deltas for matched :baseline-first and :candidate-first task IDs",
    )
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        report = compare_results(data, zero_cost_unknown=args.zero_cost_unknown, compact=args.compact or args.brief,
                                 strict_tasks=args.strict_tasks, by_order=args.by_order)
    except (OSError, OverflowError, TypeError, ValueError) as error:
        # Detailed validation errors may include a task ID or a private path.
        message = "invalid input; omit --brief for details" if args.brief else str(error)
        print(f"efficiency-eval: {message}", file=sys.stderr)
        return 2

    if args.brief:
        print(brief_report(report))
    elif args.compact:
        print(json.dumps(report, separators=(",", ":"), sort_keys=True))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
