"""Bounded, opt-in presentations of completed commands. Never rerun a command."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

MAX_SCAN = 4 * 1024 * 1024
ANSI = re.compile(r"\x1b\[[0-9;]*[mK]")
DIAGNOSTIC = re.compile(
    r"\b(?:fail(?:ed|ure|ures)?|error(?:s|\[[^\]]+\])?|panic(?:ked)?|fatal|"
    r"warning|exception|traceback|assertionerror)\b|^E\s{2,}|^\s*-->"
    r"|(?<![\w./-])[\w./-]+:\d+(?::\d+)?[: ]", re.IGNORECASE
)
SUMMARY = re.compile(
    r"^(?:Ran \d+ tests?|OK\b|Tests?:|Test Suites?:|test result:|# (?:tests|pass|fail))"
    r"|(?<!\d)\d+ (?:passed|failed|skipped|errors?)\b", re.IGNORECASE
)


def choose_view(argv: list[str]) -> str:
    # Only recognize literal, separate argv; never guess what a shell script does.
    if not argv:
        return "raw"
    cmd, args = Path(argv[0]).name, argv[1:]
    if cmd == "git" and args[:1] == ["diff"]:
        return "diff"
    if cmd == "rg":
        return "matches"
    if cmd in {"pytest", "make", "tsc", "ruff"}:
        return "checks"
    if cmd in {"cargo", "go", "npm", "pnpm", "yarn"} and args and args[0] in {
        "test", "build", "check", "lint", "clippy",
    }:
        return "checks"
    if cmd.startswith("python") and args[:2] in (["-m", "pytest"], ["-m", "unittest"]):
        return "checks"
    return "raw"


def _json_rows(data: bytes, fields: list[str]) -> list[str]:
    try:
        obj = json.loads(data)
    except (ValueError, RecursionError):
        return ["Invalid JSON; inspect the full log."]
    if isinstance(obj, dict) and isinstance(obj.get("items"), list):
        obj = obj["items"]
    rows = obj if isinstance(obj, list) else [obj]
    result = [f"{len(rows)} rows; first {min(50, len(rows))} shown"]
    for row in rows[:50]:
        if isinstance(row, dict):
            # Selection is explicit. Without fields, return keys, not values.
            value = {k: row[k] for k in fields if k in row} if fields else list(row)
            result.append(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    return result


def _checks(lines: list[str], previous: bytes | None) -> list[str]:
    def diagnostics(rows: list[str]) -> Counter[str]:
        return Counter(s.strip() for s in rows if DIAGNOSTIC.search(s) and not SUMMARY.search(s))

    found = diagnostics(lines)
    summary = [s.strip() for s in lines if SUMMARY.search(s)][-5:]
    if previous is not None:
        old = diagnostics(ANSI.sub("", previous.decode(errors="replace")).splitlines())
        added = found - old
        heading = f"{sum(added.values())} new; {sum((old - found).values())} absent vs prior log"
        return [heading, *added.keys(), *summary]
    if not found and not summary:
        return lines
    return [f"{len(found)} distinct diagnostic lines", *found.keys(), *summary]


def _matches(lines: list[str]) -> list[str]:
    groups: dict[str, list[str]] = {}
    for line in lines:
        m = re.match(r"^(.+?):(\d+:.*)$", line)
        if not m:
            return lines
        groups.setdefault(m[1], []).append(m[2])
    return [f"{len(lines)} matches in {len(groups)} files", *(
        f"{name} ({len(hits)}): " + " | ".join(hits[:3]) for name, hits in groups.items()
    )]


def _diff(lines: list[str]) -> list[str]:
    rows = []
    left = 0
    for line in lines:
        if line.startswith(("diff --git ", "Binary files ", "rename ", "new file ",
                            "deleted file ", "old mode ", "new mode ")):
            rows.append(line)
            left = 0
        elif line.startswith("@@ "):
            rows.append(line)
            left = 4
        elif left and line.startswith(("+", "-")):
            rows.append(line)
            left -= 1
    return rows or lines


def format_view(data: bytes, view: str, budget: int, *, fields: list[str],
                previous: bytes | None = None) -> str:
    if view == "json":
        rows = _json_rows(data, fields)
    else:
        lines = ANSI.sub("", data.decode(errors="replace")).splitlines()
        if view == "diff":
            rows = _diff(lines)
        elif view == "matches":
            rows = _matches(lines)
        else:
            rows = _checks(lines, previous)
    raw = "\n".join(rows).encode(errors="replace")
    if len(raw) <= budget:
        return raw.decode()
    marker = b"\n...\n"
    if budget <= len(marker):
        return raw[:budget].decode(errors="ignore")
    left = (budget - len(marker)) * 2 // 3
    right = budget - len(marker) - left
    return raw[:left].decode(errors="ignore") + marker.decode() + raw[-right:].decode(errors="ignore")
