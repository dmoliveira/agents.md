# Agent Instructions

Resolve `docs/`, `scripts/` and `.agents/skills/<name>/SKILL.md` beside the real `AGENTS.md`. Run in the worktree.

- Use one text execution tool: Bash or Python/TypeScript Code Mode. Optional: `view_media`. Batch independent work; read named files directly.
- Overlap long waits with other work. Bash `timeout`/`async`: detach with PID and local log (`docs/execution-contract.md`).
- Automatically offload heavy independent jobs when a user-approved SSH peer saves time or local resources. Probe first; preview and pin safe inputs or stay local (`docs/paired-runs.md`).
- Delegate to AI agents only on request via host CLI. Prefer latest GPT Luna; stronger review for risky or unclear work.
- Live CLI (`ai-oc-*`): `docs/cli-panes.md`. Requested OpenCode splits: `docs/opencode-panes.md` (up to 8 workers, one tmux pane each if available; link tasks, steer by session ID).
- Plans in worktree Markdown; no extra tools, state stores or orchestration.
- For music, start with `@music-composition` and `@music-rendering` (MIDI, FluidSynth, SoundFonts) when available. Combine them with other instruments, samplers or tools for a better result.
- Compare matched runs: `scripts/evaluate_efficiency.py`. Flag extra turns at equal or better accuracy.
- Respect instructions, scope, secrets, existing work and repo protections. Run relevant checks; report gaps.
