# Changelog

All notable changes to this project are documented in this file.

## 2026-12-08 (Unreleased)

### Changed
- Replaced the long tool/workflow contract with a single execution surface, Markdown task state, and recursive native CLI use.
- Added a timeout-aware Bash runner and efficiency comparison for accuracy, tokens, turns, cost, and prompt-cache hits.

## 2026-12-04

### Changed
- Refined and tightened `AGENTS.md` wording and lane-entry symmetry while preserving all rules and test contracts.
- Classified mixed review-plus-ship requests as Delivery and made merge wait for green checks plus a blocker-free review.
- Moved reporting timestamps into the response contract and defined blockers as conditions that prevent safe progress.

## 2026-12-03

### Changed
- Consolidated the shared agent contract and aligned onboarding, wiki guidance, and completed plan status.
- Made `full` concise communication the default and added context-aware, ready-only Codememory next-task summaries.
- Clarified that the portable image protocol must explicitly select the API provider.

### Added
- Portable shared skills and conformance checks for cross-tool agent guidance.
- CI checks for agent standards and generated documentation consistency.

## 2026-03-10

### Changed
- Tightened `docs/operations-loop-runbook.md` so long-running loops explicitly re-check remote state, keep moving while the next safe action is clear, and use `<CONTINUE-LOOP>` when work remains or the next slice is already known.
- Updated `docs/wiki-home-snippet.md`, `docs/wiki-home-mirror.md`, and `docs/wiki-bootstrap-runbook.md` to mirror the latest autonomous execution and remote-alignment guidance.
- Expanded `scripts/wiki_sync_check.py` so wiki sync validation enforces the updated continuation and remote-check wording.

## 2026-03-01

### Added
- Practical root `README.md` explaining parallel agent workflow, `wt flow e2e`, and the `<CONTINUE-LOOP>` continuation signal.
- Support documentation at `docs/support-the-project.md` and a reusable Wiki block at `docs/wiki-home-snippet.md`.
- MIT license at `LICENSE`.
- GitHub Pages deployment workflow at `.github/workflows/pages.yml`.
- Docs quality workflow at `.github/workflows/docs-links.yml`.
- Static docs landing page at `docs/site/index.html`.

### Changed
- `README.md` badges now include a Docs Site Deploy workflow badge.
- `README.md` badges now include a Docs Quality Checks workflow badge.
- `docs/wiki-home-snippet.md` now includes a wiki bootstrap note for `Repository not found` cases.
- `README.md` tool links now keep issue-tracking guidance internal to avoid stale external references.
- Added `docs/wiki-bootstrap-runbook.md` for first-time wiki provisioning and enabled manual dispatch for docs link checks.
- Added `Makefile` with `make help`, docs workflow dispatch targets, and wiki provisioning status checks.
- Added `make preflight`, `wiki-mirror-status`, `docs/wiki-home-mirror.md`, and `docs/operations-loop-runbook.md` for long-loop operations with wiki fallback.
- Added `scripts/wiki_sync_check.py` and `make wiki-sync-check` to keep wiki snippet and mirror content aligned.
- Added `docs/wiki-publish-alternatives.md` and `make wiki-publish-checklist` for approved fallback wiki publication workflows.
- Added `scripts/wiki_sync.py` plus `make wiki-sync-dry-run` and `make wiki-sync-apply` for controlled wiki push once remote is provisioned.
- Added `.github/workflows/wiki-probe.yml` and `make wiki-probe-dispatch` for repeatable wiki remote readiness probing.
- Added fallback sync route to `dmoliveira/agents-md-wiki-fallback` with `make wiki-fallback-sync-dry-run` and `make wiki-fallback-sync-apply`.
- Added `.github/workflows/wiki-fallback-sync.yml` and `make wiki-fallback-dispatch` for automated fallback repository sync.
- Fixed fallback sync workflow to skip dry-run/apply steps cleanly when `FALLBACK_REPO_TOKEN` is not configured.
