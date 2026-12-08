# Visual Assets

Use the single execution surface for asset files, generation CLIs, and visual-test commands. Image generation is a shell/CLI workflow, not a second agent tool; see `codex-image-cli.md` for the portable API path.

For implemented UI, prefer reproducible tests or screenshot commands. Use optional `view_media` only when visual output cannot be evaluated as text. Browser-owned consent or install steps remain user-operated; see `agent-browser.md`.

Keep curated design assets under `artifacts/design/` when they materially help implementation or review.
