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
      "prompt_tokens": 8000,
      "completion_tokens": 700,
      "cached_prompt_tokens": 5000,
      "cost_usd": 0.023
    }
  ]
}
```

Each run must contain the same unique task IDs. `passed` is the task's accuracy result; token counts, turns, cache counts, and cost must come from the runtime/provider measurement. Use the same turn definition for both runs; accuracy is reported as a fraction from `0` to `1`.

## Run and interpret

```bash
python3 scripts/evaluate_efficiency.py --input results.json
```

The JSON report includes per-task metrics and aggregate accuracy, prompt/completion/total tokens, total and mean turns, total dollar cost, and weighted prompt-cache hit rate. It flags accuracy loss and any increase in total turns when accuracy is maintained or improved. Exit codes: `0` no flagged regression, `1` regression, `2` invalid input.

Compare like with like: same tasks, model/provider, and runtime settings. Treat token, cost, and cache changes as measured outcomes; do not claim an efficiency gain from prompt length alone.
