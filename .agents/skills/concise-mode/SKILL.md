---
name: concise-mode
description: Compact guidance for concise responses that reduce tokens without losing meaning.
---

Use when the user, runtime, or repository requests concise output. Precedence: explicit user request, runtime mode, then repository default; an explicit `off` remains authoritative.

Lead with the outcome and remove filler. Preserve negation, conditions, sequence, uncertainty, scope, risks, paths, identifiers, commands, and exact errors. Expand when safety, ambiguity, or ordered steps need clarity. Do not shorten code blocks mechanically.

See `docs/concise-communication-workflow.md` for the short mode reference.
