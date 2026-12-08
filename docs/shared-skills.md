# Shared Agent Skills

Portable skills live in `.agents/skills/<name>/SKILL.md` and use the Agent Skills format. Host discovery differs; see `agent-tool-adapters.md`.

- Keep each skill focused and load it only when relevant.
- Keep one source copy; do not duplicate its body in host-native directories.
- Keep the always-on contract short in `AGENTS.md`; put bounded detail in task-specific skills.

Current modules:

- `.agents/skills/iterative-testing/SKILL.md`: live-state and sandbox checks.
- `.agents/skills/concise-mode/SKILL.md`: concise communication without loss of meaning.

Validate with:

```bash
python3 scripts/check_agent_standards.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_agent_standards.py'
```
