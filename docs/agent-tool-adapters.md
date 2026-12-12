# Agent Tool Adapters

Keep host registration details in the host's native configuration; this repository defines the portable target shape.

## Shared sources

- `AGENTS.md` is the canonical, minimal contract.
- `.agents/skills/<name>/SKILL.md` holds portable, task-specific guidance.
- Host instructions may add setup details but should not duplicate the shared contract.

When consuming via symlinks, link `AGENTS.md` and `.agents` to the same shared
checkout. Resolve the shared root on demand, without changing the project cwd:

```sh
shared=$(python3 -c 'from pathlib import Path; print(Path("AGENTS.md").resolve(strict=True).parent)')
python3 "$shared/scripts/check_agent_standards.py" --root .
python3 "$shared/scripts/evaluate_efficiency.py" --input runs.json
```

Project paths and `runs.json` stay relative to the worktree. Keep optional
durable tracking in the project's CLI workflow; never load it at startup.

## Discovery

| Host | Shared instructions | Shared skills |
| --- | --- | --- |
| OpenCode | Root/nested `AGENTS.md` | `.agents/skills/`, `.opencode/skills/` |
| Codex | Root through cwd `AGENTS.md`; local `AGENTS.override.md` takes precedence | `.agents/skills/` |
| Cursor | Root/nested `AGENTS.md` | `.agents/skills/` when supported or configured |
| Google Antigravity | `AGENTS.md`/`GEMINI.md` | `.agents/skills/` |

Keep the name and trigger in `SKILL.md` frontmatter. Put procedures in the
body, not the always-visible description. Avoid copying the same skill into
a second discovery path. Host-specific commands stay in the host profile.

## Target tool shape

Expose one text execution surface backed by Bash or direct Python/TypeScript Code Mode. It handles file access, search, edits, and commands, and accepts `timeout` plus `async` behavior as described in `docs/execution-contract.md`. Do not register separate file, search, todo, memory, or sub-agent tools. Add `view_media` only when images or screenshots cannot be safely represented as text.

For requested delegation via the host CLI, choose the latest available standard
GPT Luna when updating the host profile. Avoid model lookups per task. For
example, OpenCode can use `openai/gpt-6-luna` for scoped work and an existing
`openai/gpt-6.3-astra` parent for focused review. If Luna is unavailable,
use the host default.

References: [Agent Skills](https://agentskills.io/specification), [OpenCode instructions](https://opencode.ai/docs/instructions/), [Codex skills](https://developers.openai.com/codex/skills/), [Cursor rules](https://docs.cursor.com/context/rules), [Antigravity rules](https://antigravity.google/docs/rules/).
