# Orchestration Advanced

Use this guide when work is multi-module, high-risk, dependency-heavy, or running under process pressure.

The operating contract and default `wt flow` are in `AGENTS.md`. Use this page for advanced controls; see `docs/github-cli.md` and `docs/validation-policy.md` for delivery and validation.

## Task packets
- Use one AI run per implementation/delivery task. Read-only discovery may inspect local state without a branch, task, session, or remote mutation.
- Every packet names the lane, objective, owned paths/worktree, allowed mutations, prohibited delivery actions, acceptance criteria, checks, stop conditions, and output format.
- Default workers to read-only. Read-only workers cannot edit, commit, push, merge, delete branches/worktrees, or mutate Codememory/GitHub state. A packet that grants mutation must explicitly reclassify the worker as Implementation or Delivery and apply that lane's boundaries.
- Workers return changed paths, command/check results, failures, assumptions, risks, and a done/not-done decision.

## Worker and coordinator flow
- Read-only worker: inspect the assigned scope and return evidence.
- Implementation worker: use the assigned worktree, run the validation policy, and stop after a focused local commit; use this local boundary only when the request is explicitly `local-only`, `no-push`, or `no-PR`.
- Delivery worker: for the default implementation flow, a review-plus-ship request, or an explicit `e2e` entry signal, reconcile tracking, run PR checks, open/update the PR, and continue through merge when repository/platform protections are satisfied.
- The coordinator advances automatically when acceptance and checks pass. The default implementation or review-plus-ship request is already the Delivery entry signal unless it explicitly selects a local-only boundary.
- For default Delivery/e2e flows: check PR status/checks and overlaps, recheck `origin/main`, merge only when required checks pass, the latest review has no blocker, and repository/platform protections are satisfied, then clean up and sync.
- Follow `docs/codememory-workflow.md` for tracking/recovery and `docs/validation-policy.md` for checks/review budgets.

## Efficient orchestration
- Implement directly before delegating; delegate only independent discovery, hard tradeoffs, validation, or final-risk review.
- Keep at most one reviewer and one verifier active; do not repeat a pass on an unchanged diff.
- When pressure rises, finish the active slice, checkpoint a compact handoff, and avoid opening continuation/review work unless a blocker requires it.

## Sequencing
- Use Codememory-backed sequencing when dependencies, parallel branches, or handoffs would otherwise be lost.
- Keep the graph compact: objective, child slices, dependencies, checks, and next slice. Skip formal DAGs for tiny work.

## Optional runner commands

Use only when the host permits delegation and the selected agent/CLI is available. Run from the assigned worktree.

```bash
cd "/path/to/assigned-worktree"

# Examples for different hosts
opencode run --agent build "<task-packet>"
codex "<task-packet>"
claude "<task-packet>"
```
