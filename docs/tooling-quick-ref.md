# Tooling Quick Reference

Use the single execution surface defined in `docs/execution-contract.md` for text and command work.

## Batch and validate

Chain dependent commands with `&&`, or use one inline Python/Node script for related multi-file work. Keep output focused with normal shell filters.

```bash
rg -n "pattern" docs scripts tests
python3 scripts/check_agent_standards.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
git diff --check
```

## Async commands and evaluation

```bash
python3 scripts/agent_bash.py --timeout 5 -- 'make test'
python3 scripts/agent_bash.py --async -- 'python3 -m http.server'
python3 scripts/evaluate_efficiency.py --input results.json
```

A timed-out or async process returns its PID and local log path. See `docs/execution-contract.md` and `docs/efficiency-evaluation.md`.

## Host and publishing references

- `docs/agent-tool-adapters.md` — native host registration boundary.
- `docs/github-cli.md` — GitHub issue and PR operations.
- `docs/agent-browser.md` — browser-only blockers.
- `make help` — repository publishing and docs targets.
