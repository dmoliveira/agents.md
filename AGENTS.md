# Agent Instructions

Resolve `docs/`, `scripts/` and `.agents/skills/<name>/SKILL.md` beside the real `AGENTS.md`. Run commands in the worktree.

- Use one text execution tool: Bash or Python/TypeScript Code Mode. Optional: `view_media`. Batch independent work; read named files directly.
- Bash `timeout` or `async`: detach with PID and local log (`docs/execution-contract.md`).
- Delegate only on request via the host CLI. Prefer the latest GPT Luna; reserve stronger review for risky or unclear work.
- For requested parallel OpenCode work, follow `docs/opencode-panes.md`: up to 8 workers in separate tmux panes when available. Link tasks in the project's tracker and steer by session ID.
- Keep plans in worktree Markdown; no extra tools, state stores or orchestration.
- Compare matched runs: `scripts/evaluate_efficiency.py`. Flag extra turns at equal or better accuracy.
- Respect instructions, scope, secrets, existing work and repo protections. Run relevant checks; report gaps.
