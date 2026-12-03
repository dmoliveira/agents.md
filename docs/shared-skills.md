# Shared Agent Skills

Portable skills live in `.agents/skills/<name>/SKILL.md` and use the Agent Skills format. OpenCode, the Cursor Agents Window, and Antigravity discover this project-level location. The Grok Terminal UI needs an extra skill path; see `agent-tool-adapters.md` for host-specific discovery and precedence.

Rules:

- `AGENTS.md` remains the source-of-truth operating contract.
- `docs/` remains the canonical place for full workflow detail.
- Keep each skill focused and progressive; do not duplicate its body in a host-native directory.
- Preserve repo-mode gates and explicit user/runtime precedence when skills become discoverable.

Current modules:

- `.agents/skills/iterative-testing/SKILL.md`: compact live-state, `tmux`, and sandbox validation guidance.
- `.agents/skills/concise-mode/SKILL.md`: concise communication guidance with explicit mode precedence.

Validation:

```bash
python3 scripts/check_agent_standards.py
python3 -m unittest discover -s tests -p 'test_agent_standards.py'
```
