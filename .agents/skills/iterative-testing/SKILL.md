---
name: iterative-testing
description: Compact live-state and sandbox checks for behavior that static tests cannot prove.
---

Use when correctness depends on a running process or current session state.

- Run focused static checks first; add one realistic live or sandbox run when it changes confidence.
- Use the single execution surface and keep the run reproducible and non-interactive.
- Record the command, relevant environment, and observed result in the validation note.
- Prefer shell inspection; use `view_media` only for visual evidence that cannot be read as text.

See `docs/iterative-testing-workflow.md` for a short checklist.
