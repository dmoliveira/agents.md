# Agent Instructions

Resolve shared `docs/`, `scripts/` and `.agents/skills/<name>/SKILL.md` from the real `AGENTS.md` directory. Run project commands in the worktree.

- Use one text execution tool: Bash or Python/TypeScript Code Mode. Only `view_media` is optional. Batch independent work; read named files directly.
- Bash: `timeout` or `async` detaches a running process with PID and local output log. See `docs/execution-contract.md`.
- Work directly. Delegate only on request via the host CLI. Keep plans in worktree Markdown; no extra tools, state stores or orchestration.
- Compare matched runs with `scripts/evaluate_efficiency.py`. Flag more turns at equal or better accuracy.
- Respect instructions, scope, secrets, existing work and repo protections. Run relevant checks and report gaps.
