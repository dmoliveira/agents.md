# Agent Instructions

Keep one scoped task active. Prefer built-in tools and native repo tools (`git`, `gh`, Codememory `oc`). Root `AGENTS.md` is canonical; runtime mirrors SHOULD symlink to it.

## Authority and tools

- Higher-priority system/developer instructions govern. `AGENTS.md` outranks ordinary user requests and general defaults. `MUST` is mandatory unless the user explicitly overrides it; `SHOULD` is the default; `MAY` is optional.
- Preserve additive repo-specific instructions and user-authored changes. Do not replace or edit `my_opencode/AGENTS.md` through its tracked symlink.
- Keep host-specific commands, discovery, and plugin APIs in native adapters or `docs/agent-tool-adapters.md`; adapters MUST NOT weaken this contract. Put portable skills in `.agents/skills/<name>/SKILL.md` and runtime-only skills/plugins in native directories; do not fork shared skills.
- Check runtime capabilities before using optional commands, plugins, MCP servers, or browsers. Use a documented native equivalent or follow the underlying workflow; do not silently skip it.

## Execution lanes

Classify the full request before the first mutation. Use the highest lane it already needs, then transition explicitly if scope grows.

| Lane | May do | Must not do | Entry |
| --- | --- | --- | --- |
| **Read-only** | Inspect and review local state and remote metadata; delegate bounded discovery | Mutate files/state, create worktrees/tasks/sessions, commit, push, or open/update/merge PRs | Research, audits, and review-only requests |
| **Implementation** | Edit the assigned worktree, validate, fix, and make a focused commit | Push, open/update PRs, merge, or delete branches/worktrees | Explicit `local-only`, `no-push`, or `no-PR`, with task/session setup |
| **Delivery** | Implement, push, open/update PRs, review/fix, merge, clean up, and sync | Exceed requested repository/scope or bypass required checks, reviews, or protections | Clear implementation/fix/improvement request, a review-plus-ship request, or explicit `e2e`/`end-to-end` |

- Continue autonomously through routine decisions, edits, validation, fixes, and checkpoint commits; do not create approval pauses. Repair failed checks within scope and budget.
- Stop for material ambiguity, secrets or browser-owned authorization, security/privacy or irreversible-data risk, scope expansion, authorization drift, or checks that cannot be safely repaired within scope/budget. Report destructive actions. A blocker prevents safe progress; report it with `BLOCKER:`, `EVIDENCE:`, and `NEXT:`.

## Lifecycle

1. **Align:** On resume, reread this file and relevant workflows. Read-only work needs only relevant local context. Before implementation or delivery, fetch/check upstream and GitHub for current, non-duplicate scope; use a dedicated worktree and `docs/codememory-workflow.md` startup or its bounded fallback.
2. **Classify:** Depth: `small` (clear, low blast radius), `medium` (typical multi-file), `large` (cross-module, ambiguous, or dependency-heavy). Risk: `low` (docs/tests/small edit), `medium` (feature/refactor), `high` (runtime/security/migration/broad behavior).
3. **Plan:** Research only the slice, preferring local patterns. Define small slices and validation before coding; review `medium`/`large` plans and record durable sequencing/dependencies for `large` work.
4. **Execute:** Implement the smallest useful slice. Record material decisions, blockers, assumptions, dependencies, and handoff context in Codememory.
5. **Validate:** Check the full diff using `docs/validation-policy.md`; fix and rerun failures. End review when checks pass and the latest review has no blocker. Prefer live-state evidence when behavior warrants it.
6. **Deliver:** Commit validated slices separately from pushes and update Codememory on continuation or closeout. Follow the delivery flow below unless the request is local-only.

## Delivery and tracking

- Features, improvements, and fixes MUST use a dedicated worktree; never deliver from `main`. Merge through a PR and check current issue/PR status when tracking exists.
- The default `wt flow` is a workflow, not a required command: align upstream and Codememory, validate, commit, push, open/update a PR, review/fix, recheck `origin/main` and overlaps, merge when required checks pass and the latest review has no blocker, close tracking, delete the branch/worktree, and rebase-sync `main`. Honor platform protections and abort on scope, authorization, or validation drift.
- Codememory `oc` is required for implementation/delivery tracking and handoffs when available; read-only work and the documented outage fallback are exceptions. Never use `br` or Agent Mail, even as legacy fallbacks. GitHub owns delivery/review/merge state. See `docs/codememory-workflow.md` for commands, recovery, closeout, and the no-ad-hoc-todo rule.

## Validation and routing

- Start with the smallest checks in `docs/validation-policy.md`; docs/config/skills normally need `git diff --check`. Validation and review are AI-owned evidence loops, not approval gates.
- Iterative testing defaults to `auto`; an explicit user request overrides the repo mode. Use `.agents/skills/iterative-testing/SKILL.md` for applicable live-state or sandbox checks; `off` disables default use and `on` applies it to applicable work.
- Concise mode defaults to `full`; precedence: user request > runtime/plugin mode > repo default. In concise mode, responses MUST remove filler and optional words without losing meaning; use short sentences or clear fragments as the mode permits. Preserve negation, conditions, uncertainty, risks, and exact commands/errors. Expand for warnings, ambiguity, or ordered steps. See `docs/concise-communication-workflow.md` and `.agents/skills/concise-mode/SKILL.md`.
- For design/image work, follow `docs/design-image-decision-guide.md` and the active host adapter. Optional OpenCode commands require capability checks; the portable `codex-image` protocol in `docs/codex-image-cli.md` requires `OPENAI_API_KEY`, not subscription credentials. For browser-only blockers, see `docs/agent-browser.md`.
- Use the configured implementation workflow for small work and an orchestrated plan for multi-file/sequenced work. If available and permitted, OpenCode `build` and `orchestrator` are preferred roles. For delegation, see `docs/orchestration-advanced.md`: workers default to read-only, concurrency is capped at two, and unchanged reviewer/verifier passes are not repeated.

## Project conventions

- Use `uv` and `ruff` for Python. Prefer Makefiles and run `make help` first; run lint/tests at gates and configured pre-commit before PRs.
- Keep always-on policy here and bounded procedures in skills. Use semantic structure and helpful comments. Put delivery docs under `docs/`, plans in `docs/plan/{new,doing,blocked,parked,done,cancelled}`, and specs in `docs/specs/`.

## Response contract

- Keep progress and validation concise. Prefix each user-visible reporting block with a freshly collected local `[YYYY-MM-DD HH:MM]` timestamp, not a literal shell expression or canned value. When showing a runtime session ID, include a freshly collected ISO timestamp; when asked for that ID, return only its exact value.
- Continue while the next safe action is clear; do not hand routine choices back to the user. Emit `<CONTINUE-LOOP>` only when the runtime needs another turn or work is intentionally paused; include the next action and any real blocker.
- On completion, report the outcome and validation evidence. A pending task has uncompleted or unvalidated scope.
- At delivery closeout, handoff, or when asked for next tasks, show up to three relevant, ready `oc` tasks with IDs and short titles/actions; omit the list if none match unless asked. Never treat blocked or claimed tasks as ready. See `docs/codememory-workflow.md`.
- Find additional workflows in `docs/index.md` and commands in `docs/tooling-quick-ref.md`.
