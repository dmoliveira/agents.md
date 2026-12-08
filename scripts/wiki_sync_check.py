"""Validate alignment between wiki snippet and wiki mirror docs."""

from __future__ import annotations

import sys
from pathlib import Path

REQUIRED_BEHAVIOR = [
    "- Use one text execution surface; add `view_media` only for non-text image inspection.",
    "- Keep plans and checklists in ordinary Markdown.",
    "- Detach timed-out commands and return a local log path.",
    "- Compare accuracy, tokens, turns, cost, and prompt-cache hits.",
]

REQUIRED_SNIPPET = [
    "- Start here: [README](https://github.com/dmoliveira/agents.md)",
    "- Operating contract: [AGENTS.md](https://github.com/dmoliveira/agents.md/blob/main/AGENTS.md)",
    "- Docs hub: [docs/index.md](https://github.com/dmoliveira/agents.md/blob/main/docs/index.md)",
    "- Tooling quick reference: [docs/tooling-quick-ref.md](https://github.com/dmoliveira/agents.md/blob/main/docs/tooling-quick-ref.md)",
    "- Execution details: [docs/execution-contract.md](https://github.com/dmoliveira/agents.md/blob/main/docs/execution-contract.md)",
    "- Evaluation: [docs/efficiency-evaluation.md](https://github.com/dmoliveira/agents.md/blob/main/docs/efficiency-evaluation.md)",
    "- Support this work: [docs/support-the-project.md](https://github.com/dmoliveira/agents.md/blob/main/docs/support-the-project.md)",
    *REQUIRED_BEHAVIOR,
]

REQUIRED_MIRROR = [
    "- Start here: [README](../README.md)",
    "- Operating contract: [AGENTS.md](../AGENTS.md)",
    "- Docs hub: [docs/index.md](index.md)",
    "- Tooling quick reference: [docs/tooling-quick-ref.md](tooling-quick-ref.md)",
    "- Execution details: [docs/execution-contract.md](execution-contract.md)",
    "- Evaluation: [docs/efficiency-evaluation.md](efficiency-evaluation.md)",
    "- Support this work: [docs/support-the-project.md](support-the-project.md)",
    *REQUIRED_BEHAVIOR,
]


def missing(content: str, required: list[str]) -> list[str]:
    return [item for item in required if item not in content]


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    snippet_path = repo_root / "docs" / "wiki-home-snippet.md"
    mirror_path = repo_root / "docs" / "wiki-home-mirror.md"

    snippet = snippet_path.read_text(encoding="utf-8")
    mirror = mirror_path.read_text(encoding="utf-8")

    snippet_missing = missing(snippet, REQUIRED_SNIPPET)
    mirror_missing = missing(mirror, REQUIRED_MIRROR)
    if not snippet_missing and not mirror_missing:
        print("wiki-sync-check: ok")
        return 0

    if snippet_missing:
        print("wiki-sync-check: missing snippet entries:")
        for item in snippet_missing:
            print(f"  - {item}")

    if mirror_missing:
        print("wiki-sync-check: missing mirror entries:")
        for item in mirror_missing:
            print(f"  - {item}")

    return 1


if __name__ == "__main__":
    sys.exit(main())
