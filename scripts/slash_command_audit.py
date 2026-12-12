#!/usr/bin/env python3
"""Audit OpenCode V2 command definitions without running commands or sessions."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path


def global_config() -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
    config = root / "opencode.json"
    jsonc = root / "opencode.jsonc"
    if config.exists() and jsonc.exists():
        raise ValueError("both global files exist; specify --config")
    return jsonc if jsonc.exists() else config


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous duplicate configuration key")
        result[key] = value
    return result


def load(path: Path) -> dict:
    # Match complete quoted strings first: URLs, quotes and shell text are data.
    string = r'"(?:[^"\\]|\\.)*"'
    text = path.expanduser().read_text(encoding="utf-8-sig")
    text = re.sub(string + r"|//[^\n]*|/\*[\s\S]*?\*/",
                  lambda m: m[0] if m[0].startswith('"') else " ", text)
    text = re.sub(string + r"|,(?=\s*[}\]])",
                  lambda m: m[0] if m[0].startswith('"') else "", text)
    data = json.loads(text, object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or not isinstance(data.get("commands"), dict):
        raise ValueError("expected a V2 commands object")
    return data


def audit(path: Path, profile: Path | None = None) -> dict:
    data = load(path)
    commands = data["commands"]
    problems = []
    if not commands:
        problems.append("empty_inventory")
    if data.get("command"):
        problems.append("mixed_command_formats")
    for name, entry in sorted(commands.items()):
        if not isinstance(entry, dict):
            problems.append(f"{name}: invalid_definition")
            continue
        template = entry.get("template")
        if not isinstance(template, str) or not template.strip():
            problems.append(f"{name}: missing_template")
        elif "!`" in template:
            problems.append(f"{name}: automatic_shell")
        if "subagent" in entry and not isinstance(entry["subagent"], bool):
            problems.append(f"{name}: invalid_subagent")
        if "subtask" in entry:
            problems.append(f"{name}: legacy_subtask")
    if profile:
        expected = load(profile)
        for name in sorted(commands.keys() | expected["commands"].keys()):
            if commands.get(name) != expected["commands"].get(name):
                problems.append(f"{name}: profile_drift")
        agents = data.get("agents", {})
        for name, definition in expected.get("agents", {}).items():
            if not isinstance(agents, dict) or agents.get(name) != definition:
                problems.append(f"{name}: agent_drift")
    return {
        "result": "FAIL" if problems else "PASS",
        "config": str(path.expanduser().resolve()),
        "inventory_count": len(commands),
        "commands": sorted(commands),
        "problems": problems,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="V2 JSON or JSONC (default: global)")
    parser.add_argument("--profile", type=Path, help="require matching commands and agent definitions")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = audit(args.config or global_config(), args.profile)
    except (OSError, ValueError, RuntimeError, AttributeError):
        # Config and parse exceptions can contain credentials or prompt text.
        report = {"result": "FAIL", "commands": [], "problems": ["invalid_or_missing_v2_config"]}
    if args.json:
        print(json.dumps(report))
    else:
        print(f"{report['result']}: " + ", ".join(report["commands"] + report["problems"]))
    return int(report["result"] == "FAIL")


if __name__ == "__main__":
    raise SystemExit(main())
