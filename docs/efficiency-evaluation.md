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

To separate startup from follow-up requests, include `initial_prompt_tokens`
and `initial_cached_prompt_tokens` for every task in both runs. Count the
first model request of each session, summing the parent and each worker
once for a multi-session task. These counts are **part of** the existing
totals. Single-turn tasks have no follow-up input.

For request-level accounting, add `session_prompts` to every task on
both sides. Use one list per session, each containing `[prompt, reads]`
pairs in request order. For example, a single session with three turns:

```json
{
  "task_id": "lookup", "passed": true, "turns": 3,
  "prompt_tokens": 4800, "cached_prompt_tokens": 2800, "completion_tokens": 42,
  "session_prompts": [[[1500, 0], [1600, 1400], [1700, 1400]]]
}
```

Use counts only, without session IDs or prompt text. Include cache writes
in the first number, not in reads. Keep each worker and the parent in
separate nonempty lists. The evaluator checks request counts and token
sums against task totals. It derives initial counts from the first pair
of each session and checks any explicit initial counts against them.

For a single session with multiple user messages, also pass
`"user_turn_steps": [2, 1]` for the example above if the first two model
requests answered the first message and the last request answered the
second. Each count must be a positive integer and the sum must equal
`turns`. Omission means one user message, so a grouped question can
be compared with a split question. Keep the order of corresponding
messages consistent. The evaluator cannot infer message boundaries from
token counts and does not accept a flat list of steps for multiple sessions.

For unavailable pricing, omit `cost_usd` or use `null`. A measured `0` counts
as priced. If an exporter uses zero as a placeholder, pass `--zero-cost-unknown`
to treat all zero prices in both runs as unknown. For data mixing free and
unpriced tasks, use explicit `0` and `null` without the flag.

## Run and interpret

```bash
python3 scripts/evaluate_efficiency.py --input results.json
python3 scripts/evaluate_efficiency.py --strict-tasks --compact --input results.json
python3 scripts/evaluate_efficiency.py --strict-tasks --brief --input results.json
```

Add `--compact` for a single-line summary without task IDs or per-task
results. It keeps the same totals, pricing coverage, regression codes and
exit status. Accuracy losses use `lost_task_count`; individual increases
use `task_count` and a maximum (e.g. `max_turn_delta`). Rerun without `--compact` to locate
the affected tasks. All views support `--zero-cost-unknown`.

Use `--brief` instead of `--compact` for a short text verdict. `A -> B`
means baseline to candidate; signed numbers are candidate minus baseline.
The phase line, when measured, lists changes in prompt tokens, cache reads
and uncached input in that order. For example, `followup -550/-1152/+602`
means shorter prompts but 1,152 fewer reads, adding 602 uncached tokens.
`Uncached increases` groups only tasks that got worse. `Flags` fail the
comparison; `Diagnostics` do not. The verdict uses the same rules and exit
codes as JSON. Task IDs, tool names and input error details are omitted;
use the default report locally to investigate.

For a benchmark run in both orders, add `--by-order`:

```bash
python3 scripts/evaluate_efficiency.py --strict-tasks --zero-cost-unknown --brief --by-order --input results.json
```

Each task needs a `:baseline-first` and a `:candidate-first` trial in
both arms. The evaluator matches the entire ID before the final colon.
It shows candidate minus baseline totals in that order. For example,
`seconds -1.704/+0.045 (1 opposite)` means one task got faster in one
order and slower in the other. Opposite signs are counted per task
before summing; ties do not count. JSON exposes `comparison.by_order`
with both totals and `opposite_signs`. This breakdown does not change
the verdict or establish why the observations differed.

The report compares accuracy, turns, tokens, dollar cost, weighted prompt-cache hit rate,
and any measured time and tool counts. `priced_tasks` counts tasks with known
prices in each run. `total_cost_usd` is `null` for an incompletely priced run, and a
task's cost delta is `null` unless both prices are known. Missing prices do
not affect the regression checks.

Include cache reads and writes in `prompt_tokens` and **only reads** in
`cached_prompt_tokens`. `uncached_prompt_tokens` is the difference, including
writes. `comparison.uncached_prompt_token_delta` is candidate minus baseline.
Inspect this alongside hit rate: a larger prompt can increase both the hit
rate and uncached input. A lower hit rate alone never fails a comparison.

When initial counts are present, `comparison.prompt_delta_by_phase` splits
each candidate-minus-baseline change into `initial` and `followup` for
prompt tokens, cache reads and uncached input. Inspect
`tasks.<id>.delta.prompt_by_phase` in a full report for individual tasks.
For example, a follow-up with 985 fewer prompt tokens but 1,152 fewer
cache reads adds 167 uncached tokens even if startup was identical.
The split does not change regression thresholds or exit status.

With `session_prompts`, `comparison.followups` breaks the follow-up
delta down further. Each group counts requests and those with positive
reads on both sides. Its `prompt_tokens`, `cached_prompt_tokens` and
`uncached_prompt_tokens` are signed deltas that sum across groups to
the `followup` phase. The full report also includes
`tasks.<id>.delta.followups`. Empty groups and raw request lists are omitted.

- `paired`: the same follow-up position within the same user message.
- `resumed`: the first request for a later user message present on both
  sides. It counts toward follow-ups, not session startup.
- `extra`: unmatched follow-ups within a message. These can occur in
  the middle of a session, even when total request counts tie.
- `extra_resume`: the first request for a later message on only one side.
- `multi_session`: all follow-ups for tasks with multiple sessions on
  either side. Session order does not identify corresponding work.

Only `paired` and `resumed` track `lost_read_positions` (positive reads
to zero) and `gained_read_positions` (the reverse). The brief verdict
shows both when gains and losses would otherwise mask each other.

For example, compare `[3, 1]` with `[2, 1]`. If the first message now
needs one fewer tool result, the third baseline request is `extra`.
The fourth baseline request matches the third candidate request under
`resumed`. A cache hit on that resumed request cannot be mistaken for a
new hit on the skipped step.

Without message boundaries, compare the three-request example above with
`[[[1450, 0], [1550, 0]]]`. The brief verdict shows:

```text
Follow-ups with reads: paired 1/1 -> 0/1 (reads -1400, uncached +1350); extra 1/1 -> none (reads -1400, uncached -300)
```

Half the decrease in reads came from skipping a request. The other
half came from zero reads on a request position present in both runs.
Matching position alone does not establish identical content or eviction.

When coverage is preserved, `comparison.uncached_increases` groups only
tasks with more uncached input, even if the overall total dropped. Each
nonempty group reports `task_count` and the sum of its `extra_tokens`:

- `prompt_growth`: more prompt tokens, with equal or higher cache reads.
- `fewer_cache_reads`: fewer cache reads, with equal or fewer prompt tokens.
- `both`: a larger prompt and fewer cache reads.

These are accounting differences, not a diagnosis of provider eviction.
In the full report subtract `delta.cached_prompt_tokens` from
`delta.prompt_tokens` to get `delta.uncached_prompt_tokens`. For example,
114 fewer prompt tokens and 128 fewer cache reads mean **14 more**
uncached tokens. Check a reversed-order pair before assigning a cause.

- Losing a previously passing task is a regression even if another task improves.
- With coverage preserved, increases in total turns, tokens, elapsed seconds
  or tool calls are flagged. A latency flag is a signal to examine variance.
- With coverage preserved and total turns flat or lower, `task_turn_regression` identifies
  individual increases in `turn_deltas`. For example, 4 → 2 turns on A and
  1 → 2 on B saves one turn overall but flags B (+1). `turns_increased` still
  describes the aggregate. A rising total produces only the existing
  `turn_count_regression` turn flag.

With coverage preserved, `diagnostics` lists per-task increases in total
tokens, elapsed time and tool calls when savings elsewhere hide them.
It also reports every increase in uncached input. A task with 100 more
prompt tokens and 150 more cache reads **saves** 50 uncached tokens.
`--strict-tasks` promotes these diagnostics to failing flags:

| Code | Full report detail |
| --- | --- |
| `task_token_regression` | `token_deltas` |
| `task_uncached_prompt_regression` | `uncached_prompt_token_deltas` |
| `task_latency_regression` | `elapsed_seconds_deltas` |
| `task_tool_call_regression` | `tool_call_deltas` |

The full report maps IDs to positive deltas. A rising aggregate produces
its existing flag instead of a second flag for the same metric. Cache
and timing can vary between runs: inspect the affected pair before
attributing a change to the harness. Turn and accuracy checks always apply.

Exit codes: `0` no flagged regression, `1` regression, `2` invalid input.

Keep tasks, models and settings fixed except for the change under test. When
comparing delegation with direct work, count turns, tokens, calls and cost
across the parent, workers and reviewers exactly once. Measure wall time
end to end, including review. Judge savings from results, not prompt length.
