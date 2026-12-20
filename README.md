# Minimal Agent Harness

[![Last Commit](https://img.shields.io/github/last-commit/dmoliveira/agents.md)](https://github.com/dmoliveira/agents.md/commits/main)
[![Docs Quality Checks](https://github.com/dmoliveira/agents.md/actions/workflows/docs-links.yml/badge.svg)](https://github.com/dmoliveira/agents.md/actions/workflows/docs-links.yml)
[![Docs Site Deploy](https://github.com/dmoliveira/agents.md/actions/workflows/pages.yml/badge.svg)](https://github.com/dmoliveira/agents.md/actions/workflows/pages.yml)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Portable guidance and reference scripts for low-sprawl agent harnesses. The goal is fewer tool calls and less prompt overhead without losing task accuracy.

## Contract

- One text execution surface: Bash or direct Python/TypeScript Code Mode.
- One optional modality exception: `view_media` for images/screenshots that do not fit safely in text.
- Markdown files for plans and checklists; no task database or custom orchestration layer.
- Async Bash processes survive timeout and return a PID plus a local stdout/stderr log path.
- Matched evaluations report accuracy, tokens, turns, cost, prompt-cache hit rate and, when measured, elapsed time and tool calls.

This repository documents the portable shape and includes a reference Bash runner and evaluation CLI. Consuming runtimes own native tool registration.

## Start here

- `AGENTS.md`: minimal always-on contract
- `docs/execution-contract.md`: execution, async logs, local Markdown state, and recursive CLI use
- [OpenCode worker panes](docs/opencode-panes.md): delegate up to eight independent tasks, watch progress in tmux and send follow-ups by session ID
- [Paired runs](docs/paired-runs.md): send a small snapshot to a trusted SSH machine and run a check while you work locally
- `docs/agent-tool-adapters.md`: host-specific registration and symlinked script discovery
- `docs/runtime-slash-command-audit.md`: read-only OpenCode V2 command checks
- `docs/efficiency-evaluation.md`: input schema and comparison results
- `docs/index.md`: documentation map

## Validate

```bash
git diff --check
python3 scripts/check_agent_standards.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
```

See `docs/tooling-quick-ref.md` for commands and `docs/support-the-project.md` for ways to support maintenance.
