# Minimal Agent Harness

This is the repository mirror of the intended GitHub Wiki home page. Use it if the wiki remote is not provisioned.

- Start here: [README](../README.md)
- Operating contract: [AGENTS.md](../AGENTS.md)
- Execution details: [docs/execution-contract.md](execution-contract.md)
- Evaluation: [docs/efficiency-evaluation.md](efficiency-evaluation.md)
- Docs hub: [docs/index.md](index.md)
- Tooling quick reference: [docs/tooling-quick-ref.md](tooling-quick-ref.md)
- Support this work: [docs/support-the-project.md](support-the-project.md)

Key behavior:
- Use one text execution surface; add `view_media` only for non-text image inspection.
- Keep plans and checklists in ordinary Markdown.
- Detach timed-out commands and return a local log path.
- Compare accuracy, tokens, turns, cost, and prompt-cache hits.
