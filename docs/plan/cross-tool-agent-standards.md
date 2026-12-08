# Historical Cross-Tool Agent Standards

> Historical record: this completed plan documents the former Codememory-backed workflow. Current guidance is in `AGENTS.md` and `docs/execution-contract.md`.

**Status:** done. Codememory `epic_134` and tasks `task_6315`, `task_6316`, and `task_6317` are complete.

## Objective

Make the repository's shared agent contract and reusable workflows discoverable by OpenCode, Cursor, and Google Antigravity, while preserving repo-specific instructions and native integrations. Keep policy and skills canonical in `agents_md`; do not copy shared policy into sibling repositories.

## Classification and boundaries

- **Depth:** large — spans shared instruction policy, skill discovery, conformance checks, and a dependent sibling-runtime integration.
- **Risk:** medium for the central policy/skill-discovery slices; high for `task_6317` because adding a runtime skill source changes what an agent can discover, even though plugin enforcement remains unchanged.
- **Authority:** the root `AGENTS.md` remains canonical. Existing `my_opencode/AGENTS.md` is a tracked symlink and must not be replaced or edited through the link as part of this central slice.
- **Preservation:** keep existing repo-specific rules, OpenCode-native plugin behavior, and the local Codememory database intact. Tool adapters may add discovery or host-specific commands but must not fork the shared contract.
- **Codememory graph:** `epic_134` is the parent of `task_6315`, `task_6316`, and `task_6317`; `task_6316` depends on `task_6315`, and `task_6317` depends on `task_6316`.

## Slices

1. **Portable policy and adapter boundary (`task_6315`)**
   - Keep `AGENTS.md` as the shared always-on contract and clearly distinguish portable requirements from optional host-native capabilities.
   - Add a compatibility/adapter guide that maps supported shared discovery locations and identifies where tool-specific rules, commands, plugins, and APIs belong.
   - Preserve existing `AGENTS.md` authority, repo-specific instructions, and sibling symlink behavior.
   - Validation: `git diff --check`; check that lane names, authority precedence, Codememory outage behavior, delegation ownership, validation gates, and concise-mode fallback remain semantically consistent; verify each discovery claim against official product docs.
2. **Shared skills and conformance (`task_6316`, depends on 6315)**
   - Put reusable skills in the common `.agents/skills/<name>/SKILL.md` layout; keep one canonical copy and update all repository links.
   - Add a dependency-free structural checker for the Agent Skills metadata/layout and the shared adapter contract. Reject missing `name`/`description`, invalid or overlong names, a name that differs from its skill directory, and empty or overlong descriptions.
   - Preserve the existing iterative-testing mode gate (`off`/`auto`/`on`) and concise-mode precedence when these skills become discoverable.
   - Validation: run the checker against the repository, run unit tests for valid and malformed fixtures, confirm no stale skill paths remain, and run `git diff --check`.
3. **OpenCode runtime alignment (`task_6317`, depends on 6316)**
   - In a dedicated `my_opencode` worktree, verify that the tracked `AGENTS.md` symlink still points to and resolves the intended canonical file; preserve all 14 OpenCode-specific skills.
   - Add the smallest integration needed to expose central portable skills, and document the plugin boundary: keep lifecycle/TUI/session enforcement native; share only deterministic host-neutral logic where it is justified. Do not add MCP as a substitute for synchronous host enforcement.
   - Validation: inspect bootstrap behavior before changing it; verify the symlink target and all 14 local skill paths/contents; run the full required `my_opencode` checks plus an isolated OpenCode discovery probe that confirms shared and local skill IDs coexist without duplicate-ID overrides. Check that the iterative-testing skill retains its `off`/`auto`/`on` trigger and concise-mode explicit-`off` precedence. Do not change or claim new plugin enforcement behavior.

## Completion evidence

- Official discovery behavior is documented with links for [OpenCode instructions](https://opencode.ai/docs/instructions/) and [skills](https://opencode.ai/docs/skills/), [Cursor rules and skills](https://cursor.com/docs/skills), [Antigravity rules and skills](https://antigravity.google/docs/customization-discovery/), and the [Agent Skills specification](https://agentskills.io/specification).
- The structural conformance check passes, malformed skill metadata is rejected, and no stale skill links remain.
- Sibling integration retains its `AGENTS.md` symlink and local OpenCode skills; plugin guidance accurately distinguishes host callbacks from portable deterministic logic.
- Each tracked slice is validated and delivered through its scoped PR flow; no database reset/migration or plugin security-boundary change is included.
