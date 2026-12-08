# Live-State Testing

Use a live or sandbox run when current process/session state can hide a failure that static checks will miss. Run focused tests first, then add one realistic isolated check if it materially improves confidence.

Use the single execution surface. For long commands, let the async runner return its PID and local log path. Keep the command reproducible and non-interactive; prefer shell inspection over browser automation. Use `view_media` only when visual evidence is needed.

Record the command, relevant environment, and observed result in the validation note. This supplements, not replaces, unit, lint, or build checks.
