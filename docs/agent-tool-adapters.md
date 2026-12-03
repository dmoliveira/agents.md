# Agent Tool Adapters

Use this page to keep the shared repository contract portable without pretending that agent hosts have identical extension APIs.

## Shared sources

- `AGENTS.md` is the canonical repository operating contract. OpenCode, Cursor, and Google Antigravity all support it as project guidance.
- `.agents/skills/<name>/SKILL.md` is the shared location for reusable Agent Skills. Keep one source copy and use only standard metadata (`name`, `description`) in portable skill frontmatter unless every target host supports an optional field.
- Repository-specific instructions remain additive. Native host rules and plugin configuration may point to shared sources or add host-only behavior, but must not duplicate or override the shared authority, safety, or validation rules.

## Discovery matrix

| Host | Shared instructions | Shared skills | Native extensions |
| --- | --- | --- | --- |
| OpenCode | Root/nested `AGENTS.md` | `.agents/skills/` and `.opencode/skills/` | Project config, agents, commands, tools, plugins, and MCP |
| Cursor | Root/nested `AGENTS.md` | Agents Window: `.agents/skills/` and `.cursor/skills/`; Grok Terminal UI: `.grok/skills/` or configured paths | Rules, plugins, commands, agents, hooks, and MCP vary by surface |
| Google Antigravity | `AGENTS.md`/`GEMINI.md` and `.agents/rules/*.md` | `.agents/skills/` | `.agents/rules/`, agents, plugins, hooks, manifests, and MCP |

Discovery is additive and differs in precedence, scoping, and refresh behavior. Consult the current host documentation before relying on a nested rule, symlink, manifest, or native extension. Antigravity scans workspace customizations only to its repository boundary and has a one-level default scan for skills and rules. The Grok Terminal UI does not discover project `.agents/skills/` by default; configure an extra skill path when needed.

Official references:

- [Agent Skills specification](https://agentskills.io/specification)
- [OpenCode instructions](https://opencode.ai/docs/instructions/) and [skills](https://opencode.ai/docs/skills/)
- [Cursor/Grok Agents Window rules](https://docs.grok.com/build/agents-window/rules) and [skills](https://docs.grok.com/build/agents-window/skills); [Grok Terminal UI skills](https://docs.grok.com/build/features/skills-plugins-marketplaces)
- [Antigravity rules](https://antigravity.google/docs/rules/) and [customization discovery](https://antigravity.google/docs/customization-discovery/)

## Adapter boundaries

- Keep the shared policy and deterministic reusable workflows host-neutral. Add only the smallest native adapter needed to register or invoke them.
- Host-specific slash commands, lifecycle callbacks, UI/TUI integration, session identity, and admission/security enforcement remain native to that host. Do not imply that an MCP server or an external CLI can replace synchronous host enforcement.
- Share business logic behind a stable library or JSON CLI only when multiple hosts genuinely need the same deterministic operation. Each host adapter must preserve its own authorization, lifecycle ordering, and fail-closed behavior.
- In `my_opencode`, keep OpenCode plugin code and its 14 `.opencode/skills/` modules native. The tracked `AGENTS.md` symlink points to the central contract; any shared-skill wiring must be additive and must not replace local skills.
- When a host-only feature is unavailable, use the underlying documented workflow or report a concrete blocker. Never weaken the shared contract to fit a less capable host.
