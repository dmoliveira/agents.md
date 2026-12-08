# Agent Instructions

Root `AGENTS.md` is canonical. Portable skills live in `.agents/skills/<name>/SKILL.md`.

- Use one text execution tool (Bash or direct Python/TypeScript Code Mode) for file, search, and command work. Do not add separate file, search, todo, memory, or worker tools. `view_media` is the only optional modality tool.
- Bash accepts `timeout` and `async`; on timeout, leave the process running and return its PID plus a local stdout/stderr log path. See `docs/execution-contract.md`.
- Keep plans and checklists in ordinary Markdown in the worktree. Invoke the host's own CLI through Bash for needed subtasks; do not add a state database, workflow engine, or spawn wrapper.
- Compare matched task runs with `scripts/evaluate_efficiency.py`; flag increased turns whenever accuracy is maintained.
- Respect higher-priority instructions, user scope, secrets, existing work, and repository protections. Run relevant checks and report outcomes.
