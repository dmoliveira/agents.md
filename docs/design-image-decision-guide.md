# Design image decision guide

Use this guide when a task touches UX visuals, design artifacts, or image generation.

## Use image/design generation when

- you are exploring concepts before implementation
- you need icons, palettes, wireframes, mockups, hero drafts, or typography directions
- a screenshot or product brief needs stronger visual directions
- the question is **what could this look like?**

## Use browser review when

- the UI already exists and needs verification
- you need responsive, accessibility, loading, empty, or error-state checks
- the task crosses a browser-owned boundary such as OAuth, install, re-auth, or scope acceptance
- the question is **how does the real thing behave?**

## Recommended split

- if you are using the `my_opencode` OpenCode runtime: concept and asset planning -> `/ox-design`
- if you are using the `my_opencode` OpenCode runtime: explicit OpenAI-backed artifact generation -> `/image`
- if you are using the `my_opencode` OpenCode runtime: real implemented UX review -> `/ox-ux`
- otherwise: use your repo-local design workflow for concepting/assets and keep browser usage scoped to implemented-UI validation or narrow browser-owned blockers

## Use the public `codex-image` CLI for portable API generation

For portable shell-only generation, follow [the `codex-image` protocol](codex-image-cli.md). This repo requires `--provider api` and `OPENAI_API_KEY`; the binary's default may use a subscription provider. The protocol covers dry-run verification, cost, output safety, and retry boundaries.

## Artifact posture

When design outputs matter to delivery, keep them repo-native under:

```text
artifacts/design/
```

Commit curated assets when they materially help implementation, review, or communication.

## Runtime checks for agents

When `my_opencode` is available, agents should check the effective image workflow before generating assets:

```text
/image access --json
/image preference show --json
/image location show --json
```

Interpretation:

- `/image access --json` tells you whether the stable API-backed path and any experimental local Codex path are available.
- `/image preference show --json` tells you which provider will actually be used when the prompt does not pass `--provider`.
- `/image location show --json` tells you where generated artifacts will land by default.

Treat provider and output preferences as repo-local, not universal defaults.
