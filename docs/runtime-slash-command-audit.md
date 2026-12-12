# Runtime Slash Command Audit

`make slash-audit` checks the global OpenCode V2 `commands` map at
`$XDG_CONFIG_HOME/opencode/opencode.json` (default `~/.config/opencode`),
including symlinks and JSONC. Select a file with `--config` if both exist.

From a consuming checkout, resolve `shared` as in
[Agent Tool Adapters](agent-tool-adapters.md), then run:

```sh
python3 "$shared/scripts/slash_command_audit.py" --profile profiles/lean-v2.json --json
```

`--profile` compares all command definitions and the profile's named agents,
including the reviewer's permissions. Extra generated agents are fine.
Duplicate keys, missing templates, inline shell expansion, legacy `subtask`,
mixed legacy inventory and drift
fail the check. Output contains names and problem codes, never template bodies
or provider settings.

This checks one file, not project overlays or discovered Markdown commands.
It does not start OpenCode, invoke shortcuts, refresh a digest or write session
state. Use an isolated runtime for end-to-end tests.
