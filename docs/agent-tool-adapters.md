# Agent Tool Adapters

Keep host registration details in the host's native configuration; this repository defines the portable target shape.

## Shared sources

- `AGENTS.md` is the canonical, minimal contract.
- `.agents/skills/<name>/SKILL.md` holds portable, task-specific guidance.
- Host instructions may add setup details but should not duplicate the shared contract.

## Discovery

| Host | Shared instructions | Shared skills |
| --- | --- | --- |
| OpenCode | Root/nested `AGENTS.md` | `.agents/skills/`, `.opencode/skills/` |
| Cursor | Root/nested `AGENTS.md` | `.agents/skills/` when supported or configured |
| Google Antigravity | `AGENTS.md`/`GEMINI.md` | `.agents/skills/` |

Discovery and plugin APIs differ. Check current host documentation before relying on a native extension.

## Target tool shape

Expose one text execution surface backed by Bash or direct Python/TypeScript Code Mode. It handles file access, search, edits, and commands, and accepts `timeout` plus `async` behavior as described in `docs/execution-contract.md`. Do not register separate file, search, todo, memory, or sub-agent tools. Add `view_media` only when images or screenshots cannot be safely represented as text.

Use the host's native agent CLI through that execution surface when recursive subtasks are useful. Do not build an orchestration wrapper. This repository documents the contract; each consuming host owns its own tool registration.

References: [Agent Skills](https://agentskills.io/specification), [OpenCode instructions](https://opencode.ai/docs/instructions/), [Cursor rules](https://docs.grok.com/build/agents-window/rules), [Antigravity rules](https://antigravity.google/docs/rules/).
