# Efficiency Evaluation

Compare baseline and candidate runs on the same task IDs. Record provider-reported usage rather than estimating tokens from transcript text.

## Input

Pass a JSON file to `scripts/evaluate_efficiency.py`:

```json
{
  "baseline": [
    {
      "task_id": "task-001",
      "passed": true,
      "turns": 5,
      "elapsed_seconds": 6.2,
      "tool_calls": 4,
      "prompt_tokens": 12000,
      "completion_tokens": 900,
      "cached_prompt_tokens": 7000,
      "cost_usd": 0.034
    }
  ],
  "candidate": [
    {
      "task_id": "task-001",
      "passed": true,
      "turns": 4,
      "elapsed_seconds": 4.7,
      "tool_calls": 3,
      "prompt_tokens": 8000,
      "completion_tokens": 700,
      "cached_prompt_tokens": 5000,
      "cost_usd": 0.023
    }
  ]
}
```

Each run must contain the same unique task IDs. `passed` is the task's accuracy result; token counts, turns and cache counts come from the runtime. Use the same turn definition for both runs; accuracy is reported as a fraction from `0` to `1`.

Optional measurements: supply wall time as `elapsed_seconds` and tool invocations
as `tool_calls` or a `tools` array of names (one per call, including repeats).
Provide each of these fields for every task in both runs or omit it throughout.
The report omits tool names.

For unavailable pricing, omit `cost_usd` or use `null`. A measured `0` counts
as priced. If an exporter uses zero as a placeholder, pass `--zero-cost-unknown`
to treat all zero prices in both runs as unknown. For data mixing free and
unpriced tasks, use explicit `0` and `null` without the flag.

## Run and interpret

```bash
python3 scripts/evaluate_efficiency.py --input results.json
```

Add `--compact` for a single-line summary without task IDs or per-task
results. It keeps the same totals, pricing coverage, regression codes and
exit status. Accuracy losses use `lost_task_count`; hidden turn increases
use `task_count` and `max_turn_delta`. Rerun without the flag to locate
the affected tasks. Both views support `--zero-cost-unknown`.

The report compares accuracy, turns, tokens, dollar cost, weighted prompt-cache hit rate,
and any measured time and tool counts. `priced_tasks` counts tasks with known
prices in each run. `total_cost_usd` is `null` for an incompletely priced run, and a
task's cost delta is `null` unless both prices are known. Missing prices do
not affect the regression checks.

Include cache reads and writes in `prompt_tokens` and **only reads** in
`cached_prompt_tokens`. `uncached_prompt_tokens` is the difference, including
writes. `comparison.uncached_prompt_token_delta` is candidate minus baseline.
Inspect this alongside hit rate: a larger prompt can increase both the hit
rate and uncached input. This diagnostic does not change the exit policy.

- Losing a previously passing task is a regression even if another task improves.
- With coverage preserved, increases in total turns, tokens, elapsed seconds
  or tool calls are flagged. A latency flag is a signal to examine variance.
- With coverage preserved and total turns flat or lower, `task_turn_regression` identifies
  individual increases in `turn_deltas`. For example, 4 → 2 turns on A and
  1 → 2 on B saves one turn overall but flags B (+1). `turns_increased` still
  describes the aggregate. A rising total produces only the existing
  `turn_count_regression` turn flag.

Exit codes: `0` no flagged regression, `1` regression, `2` invalid input.

Keep tasks, models and settings fixed except for the change under test. When
comparing delegation with direct work, count turns, tokens, calls and cost
across the parent, workers and reviewers exactly once. Measure wall time
end to end, including review. Judge savings from results, not prompt length.
