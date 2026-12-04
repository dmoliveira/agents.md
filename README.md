# AGENTS.md Playbook for Parallel Delivery 🤝

[![Last Commit](https://img.shields.io/github/last-commit/dmoliveira/agents.md)](https://github.com/dmoliveira/agents.md/commits/main)
[![Open Issues](https://img.shields.io/github/issues/dmoliveira/agents.md)](https://github.com/dmoliveira/agents.md/issues)
[![Stars](https://img.shields.io/github/stars/dmoliveira/agents.md?style=social)](https://github.com/dmoliveira/agents.md)
[![Docs Quality Checks](https://github.com/dmoliveira/agents.md/actions/workflows/docs-links.yml/badge.svg)](https://github.com/dmoliveira/agents.md/actions/workflows/docs-links.yml)
[![Docs Site Deploy](https://github.com/dmoliveira/agents.md/actions/workflows/pages.yml/badge.svg)](https://github.com/dmoliveira/agents.md/actions/workflows/pages.yml)
[![Docs](https://img.shields.io/badge/docs-in_repo-0a7ea4)](docs/)
[![Wiki](https://img.shields.io/badge/wiki-github-1f6feb)](https://github.com/dmoliveira/agents.md/wiki)
[![GitHub Pages](https://img.shields.io/badge/site-github_pages-2ea44f)](https://dmoliveira.github.io/agents.md/)
[![Visuals: GPT-Image-models](https://img.shields.io/badge/visuals-gpt--image--models-ff7f50)](https://platform.openai.com/docs/guides/image-generation)
[![Support](https://img.shields.io/badge/support-future_projects-ffb300?logo=githubsponsors&logoColor=white)](docs/support-the-project.md)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Practical guidance for running AI agents in parallel with a consistent, auditable, and non-chaotic workflow.

This repository centers on a production-style `AGENTS.md` contract so agents can:
- keep one scoped task active,
- recover execution state from Codememory instead of chat history,
- execute in dedicated worktrees,
- deliver focused commits and PRs,
- validate before merge,
- and continue autonomously, using `<CONTINUE-LOOP>` only when the runtime needs another turn or work is intentionally paused.

## Why this exists 🧭

Most teams do not fail from lack of AI capability; they fail from coordination drift.

This playbook focuses on practical controls for multi-agent execution:
- predictable task ownership with native issue IDs,
- durable internal task/session memory through Codememory,
- e2e worktree flow (`wt flow`) for safe branch isolation,
- remote alignment checks before implementation and again right before merge,
- autonomous execution that keeps moving while a safe next step is clear,
- key-gate validation (pre-PR required, pre-merge conditional),
- concise final-response patterns that make pending work obvious.

## Start in 5 minutes ⏱️

1. Read `AGENTS.md` and classify the full request. Review-only work needs only relevant context and can skip the remaining steps.
2. For implementation or delivery, check upstream and GitHub for overlap.
3. Check Codememory with `oc current`, `oc next`, and `oc queue`; resume a known task with `oc resume`.
4. When Codememory is available, create or attach the scoped task and worktree-bound session; otherwise use its documented fallback. Use a GitHub issue when relevant; not every request needs one.
5. Implement in a dedicated worktree, validate, and follow the requested delivery boundary.

For full command detail, use:
- `docs/index.md`
- `docs/codememory-workflow.md`
- `docs/codememory-conventions.md`
- `docs/tooling-quick-ref.md`
- `docs/design-image-decision-guide.md`
- `docs/codex-image-cli.md`
- `docs/github-cli.md`
- `docs/validation-policy.md`
- `docs/orchestration-advanced.md`
- `make help` for operator shortcuts
- `make preflight` for wiki/Pages publication or preflight changes; it regenerates `docs/site/index.html`

## What is in this repo 📚

- `AGENTS.md`: source-of-truth operating contract. Repo-root `AGENTS.md` is canonical; runtime mirrors should symlink to it rather than copy it.
- `docs/index.md`: concise hub for core workflow, planning, and wiki docs.
- `docs/codememory-workflow.md`, `docs/codememory-conventions.md`, `docs/tooling-quick-ref.md`, `docs/github-cli.md`, `docs/validation-policy.md`, `docs/orchestration-advanced.md`: daily operator references.
- `docs/release-notes-template.md`: minimal template for friendly, concise release notes and PR summaries.
- `docs/codex-image-cli.md`: API-key-only image CLI protocol for non-interactive agents.
- `docs/plan/README.md`: status model for long-form AI planning docs under `docs/plan/`.
- `docs/site/index.html`: generated GitHub Pages landing page with recent changelog entries and a release link.
- `docs/wiki-*`: wiki provisioning, mirror, and fallback publication docs.
- `Makefile`: non-interactive operator shortcuts for docs workflows and checks.

For ongoing readiness checks, run `make wiki-probe-dispatch` to trigger the scheduled wiki probe workflow on demand.
For publishable fallback sync, use `make wiki-fallback-sync-dry-run` and `make wiki-fallback-sync-apply`.
For automated fallback sync in CI, configure `FALLBACK_REPO_TOKEN` and run `make wiki-fallback-dispatch`.

## Workflow highlights (adaptive loop + wt flow e2e) 🔁

- Default execution loop: resume, classify, research, plan (review medium/large work), define validation, execute, review/fix, commit the validated slice, update Codememory, then continue or close.
- Classify the full request and use the highest lane it already needs. Review-only work stays read-only. A review-plus-ship request, or a clear implementation/fix/improvement request, runs the complete delivery loop by default. Use `local-only`, `no-push`, or `no-PR` when the work must stop after local validation and commit.
- Asking an agent to do work "end-to-end"/"e2e" is equivalent to the default: run the loop inside `wt flow`, then continue through PR, risk-based review/fix/improve, merge when required checks pass and the latest review has no blocker, worktree cleanup, and local `main` sync unless the request explicitly narrows the stop point.
- Concise communication defaults to `full`; explicit user and runtime modes can override it. At closeout or handoff, show relevant ready `oc` tasks when available.
- create a dedicated worktree and branch for each implementation slice,
- recover or create task/session state in Codememory before coding,
- check remote branch and PR state before implementing so overlapping AI work is caught early,
- define validation before coding,
- iterate quickly, then commit once per validated slice,
- run review/fix/improve passes according to risk,
- do one final upstream/overlap check before merge to avoid stale or conflicting changes,
- open PR, validate checks, merge when required checks pass and the latest review has no blocker,
- for delivery, clean up the worktree, sync `main`, and close or update any related issue.

Initial checks for implementation or delivery:

```bash
git fetch origin
gh pr status
oc current
oc next --scope dmoliveira/agents.md --limit 5
```

Use `docs/codememory-workflow.md` for task/session setup and `docs/tooling-quick-ref.md` for validation and delivery commands. Preserve existing work when syncing.

## Continuation signal ✨

Continue autonomously while the next safe action is clear. Emit `<CONTINUE-LOOP>` only when the runtime needs a new turn or work is intentionally paused; do not use it as a routine handoff or approval prompt.
Do not bounce small choices like naming, wording, file placement, or ordering back to the user when a repo-consistent default is obvious; make the call and continue. Stop with `BLOCKER:`, `EVIDENCE:`, and `NEXT:` only for material ambiguity, secrets, security/privacy, scope, or an unresolved check.
For visible progress notes, command summaries, and local test reporting, use one local timestamp prefix per related block collected from the shell at runtime (for example by running `date +"%Y-%m-%d %H:%M"` first and then prefixing the block with the resulting value in the format `[YYYY-MM-DD HH:MM]`) so execution history is easier to trace without adding noise to every line. Do not print the literal `$(date ...)` form in the response.

## External tools used 🔧

- `oc`: Codememory CLI for internal execution tracking and AI handoffs.
- native GitHub issue tracking via `gh` and repository workflows.
- `gh`: GitHub CLI for PR lifecycle and checks.
- `uv`: Python environment and package tooling.
- `ruff`: Python lint/format.
- `rg` and `fd`: fast search and discovery.

The GitHub Pages site is generated from repo notes with `make site-build` and deployed by `.github/workflows/pages.yml`.

Useful links:
- GitHub CLI (`gh`): https://cli.github.com/
- uv: https://docs.astral.sh/uv/
- Ruff: https://docs.astral.sh/ruff/
- ripgrep (`rg`): https://github.com/BurntSushi/ripgrep
- fd: https://github.com/sharkdp/fd

Native issue and PR command usage is documented in `AGENTS.md`, `docs/index.md`, `docs/tooling-quick-ref.md`, and `docs/github-cli.md`.
Codememory usage is documented in `AGENTS.md`, `docs/codememory-workflow.md`, `docs/codememory-conventions.md`, and `docs/tooling-quick-ref.md`.

## Docs, Wiki, and GitHub Pages 🌐

- Docs folder: `docs/`
- Wiki home: https://github.com/dmoliveira/agents.md/wiki
- GitHub Pages site: https://dmoliveira.github.io/agents.md/

If you maintain this repo, keep README, docs, wiki, and pages aligned so new contributors can onboard quickly.

## Support this project 💛

If this helps your team ship faster and safer, consider supporting maintenance and future open projects:
- Donation options: `docs/support-the-project.md`
- GitHub Sponsors: https://github.com/sponsors/dmoliveira

Every contribution (code, docs, sponsorship, issue triage) keeps the playbook useful and current.
