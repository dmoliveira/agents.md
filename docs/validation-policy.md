# Validation Policy

Run the smallest checks that directly cover the change.

- Prompt/docs/config changes: `git diff --check` and the relevant policy tests.
- Python scripts: run their focused tests plus the full unittest suite when behavior is shared.
- Async runner changes: verify normal completion, nonzero exit status, timeout detachment, and later log output.
- Harness comparisons: use the same matched task set and `scripts/evaluate_efficiency.py`. Accuracy loss or more turns at maintained accuracy is a regression.
- Inspect generated documentation after regeneration. Do not claim token or cost savings without measured results.

For this repository, the standard checks are:

```bash
python3 scripts/check_agent_standards.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
git diff --check
```
