# Agent Instructions

Keep one scoped task active. Prefer built-in and native repo tools (`git`, `gh`, Codememory `oc`). Root `AGENTS.md` is canonical; runtime mirrors SHOULD symlink to it.

## Authority and tools

- Higher-priority system/developer instructions govern; otherwise `AGENTS.md` outranks ordinary user requests and defaults. `MUST` holds unless explicitly overridden by the user; `SHOULD` is default; `MAY` is optional.
- Preserve additive repo instructions and user-authored changes; never replace or edit `my_opencode/AGENTS.md` through its tracked symlink.
- Keep host-specific commands, discovery, and plugin APIs in native adapters or `docs/agent-tool-adapters.md`; adapters MUST NOT weaken this contract. Put portable skills in `.agents/skills/<name>/SKILL.md` (no forks) and runtime-only skills/plugins in native directories.
- Check runtime capabilities before using optional commands, plugins, MCP servers, or browsers; use a documented native equivalent or underlying workflow instead of silently skipping.

## Execution lanes

Classify the full request before the first mutation. Use the highest lane it already needs, then transition explicitly if scope grows.

| Lane | May do | Must not do | Entry |
| --- | --- | --- | --- |
| **Read-only** | Inspect/review local state and remote metadata; delegate bounded discovery | Mutate files/state, create worktrees/tasks/sessions, commit, push, or open/update/merge PRs | Research, audits, and review-only requests |
| **Implementation** | Edit assigned worktree, validate, fix, and make a focused commit | Push, open/update PRs, merge, or delete branches/worktrees | Explicit `local-only`, `no-push`, or `no-PR` |
| **Delivery** | Implement, push, open/update PRs, review/fix, merge, clean up, and sync | Exceed requested repo/scope or bypass required checks, reviews, or protections | Clear implementation/fix/improvement, review-plus-ship request, or explicit `e2e`/`end-to-end` |

- Work autonomously through routine decisions, edits, validation, fixes, and checkpoint commits without approval pauses; repair failed checks within scope and budget.
- Stop for material ambiguity, secrets/browser auth, security/privacy or irreversible-data risk, scope expansion, authorization drift, or checks unrepairable within scope/budget. Report destructive actions, and report blockers preventing safe progress via `BLOCKER:`, `EVIDENCE:`, and `NEXT:`.

## Lifecycle

1. **Align:** On resume, reread this file and relevant workflows. Read-only work skips worktree/tracking setup and checks only relevant context. Otherwise, fetch/check upstream and GitHub for current, non-duplicate scope, use a dedicated worktree, and run `docs/codememory-workflow.md` startup (or bounded fallback).
2. **Classify:** Depth: `small` (clear, low blast radius), `medium` (typical multi-file), `large` (cross-module, ambiguous, or dependency-heavy). Risk: `low` (docs/tests/small edit), `medium` (feature/refactor), `high` (runtime/security/migration/broad behavior).
3. **Plan:** Research only the slice, preferring local patterns. Define small slices and validation before coding; review `medium`/`large` plans and record sequencing/dependencies in Codememory for `large` work.
4. **Execute:** Implement the smallest useful slice; record material decisions, blockers, assumptions, dependencies, and handoff context in Codememory.
5. **Validate:** Check full diff per `docs/validation-policy.md` (live-state evidence when warranted); fix/rerun failures until checks pass and latest review has no blocker.
6. **Deliver:** Commit validated slices separately before pushing, update Codememory on continuation/closeout, and follow the delivery flow below unless local-only.

## Delivery and tracking

- Features, improvements, and fixes MUST use a dedicated worktree (never deliver from `main`), check current issue/PR status when tracked, and merge via PR.
- `wt flow` is a default workflow, not a required command: align upstream/Codememory, validate, commit, push, open/update PR, review/fix, recheck `origin/main` and overlaps, merge when required checks pass and the latest review has no blocker, close tracking, delete branch/worktree, and rebase-sync `main`. Honor platform protections; abort on scope, authorization, or validation drift.
- Codememory `oc` is required for implementation/delivery tracking and handoffs when available (read-only work and outage fallback excepted). Never use `br` or Agent Mail, even as fallbacks. GitHub owns delivery/review/merge state; see `docs/codememory-workflow.md` for commands, recovery, closeout, and the no-ad-hoc-todo rule.

## Validation and routing

- Start with smallest checks in `docs/validation-policy.md` (docs/config/skills normally need `git diff --check`). Validation and review are AI-owned evidence loops.
- Iterative testing defaults to `auto` (user request overrides; `off` disables default use, `on` applies to applicable work). Use `.agents/skills/iterative-testing/SKILL.md` for live-state or sandbox checks.
- Concise mode defaults to `full` (user request > runtime/plugin mode > repo default). Drop filler/optional words without losing meaning, using short sentences or fragments as mode permits; preserve negation, conditions, uncertainty, risks, and exact commands/errors, expanding for warnings, ambiguity, or ordered steps (`docs/concise-communication-workflow.md`, `.agents/skills/concise-mode/SKILL.md`).
- Design/image work follows `docs/design-image-decision-guide.md` and active host adapter (`docs/codex-image-cli.md` requires `OPENAI_API_KEY`, not subscription credentials). Browser-only blockers: `docs/agent-browser.md`.
- Use configured workflow for small work and orchestrated plan for multi-file/sequenced work (preferring OpenCode `build` and `orchestrator` when available and permitted). Per `docs/orchestration-advanced.md`: workers default to read-only, max concurrency is 2, and unchanged reviewer/verifier passes do not repeat.

## Project conventions

- Python: use `uv` and `ruff`. Prefer Makefiles (`make help` first); run lint/tests at gates and configured pre-commit before PRs.
- Keep always-on policy here and bounded procedures in skills; use semantic structure and helpful comments. Put delivery docs under `docs/`, plans in `docs/plan/{new,doing,blocked,parked,done,cancelled}`, and specs in `docs/specs/`.

## Response contract

- Keep progress/validation concise. Prefix each user-visible reporting block with a freshly collected local `[YYYY-MM-DD HH:MM]` timestamp (never a literal shell expression or canned value). With a runtime session ID, include a fresh ISO timestamp; when asked for that ID, return only its exact value.
- Continue while the next safe action is clear; emit `<CONTINUE-LOOP>` only when the runtime needs another turn or work is intentionally paused, naming the next action and any real blocker.
- Report outcome and validation evidence on completion; a pending task has uncompleted or unvalidated scope.
- At delivery closeout, handoff, or when asked for next tasks, list up to 3 relevant, ready `oc` tasks (ID + short title/action), omitting if none match unless asked; never treat blocked or claimed tasks as ready (`docs/codememory-workflow.md`).
- More workflows: `docs/index.md`; commands: `docs/tooling-quick-ref.md`.
