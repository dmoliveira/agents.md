"""Bounded, opt-in presentations of completed commands. Never rerun a command."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

MAX_SCAN = 4 * 1024 * 1024
ANSI = re.compile(r"\x1b\[[0-9;]*[mK]")
DIAGNOSTIC = re.compile(
    r"\b(?:fail(?:ed|ure|ures)?|errors?|panic(?:ked)?|fatal|exception|traceback)\b|^E\s{2,}",
    re.IGNORECASE,
)
WARNING = re.compile(r"\bwarnings?\b", re.IGNORECASE)
LOCATION = re.compile(r"^-->|(?<![\w./-])[\w./-]+:\d+(?::\d+)?[: ]")
FRAME = re.compile(r'^\s+File "(.+)", line (\d+)')
EXCEPTION = re.compile(r"^(?:[\w.]+(?:Error|Exception|Interrupt)|Exception|SystemExit)(?::|$)")
SET_DIFF = re.compile(r"^(?:AssertionError: )?Items in the (?:first|second) set but not the (?:second|first):$")
SET_ITEM = re.compile(r"""^(?:b?['"]|\(|frozenset\(|(?:None|True|False|-?\d[\d.eE+-]*)$)""")
CHECK_FAILED = re.compile(r":\s*FAIL(?:ED)?$", re.IGNORECASE)
SUMMARY = re.compile(
    r"^(?:Ran \d+ tests?|OK\b|FAILED \((?:failures|errors)=|Tests?:|Test Suites?:|test result:|# (?:tests|pass|fail))"
    r"|(?<!\d)\d+ (?:passed|failed|skipped|errors?)\b", re.IGNORECASE
)


def choose_view(argv: list[str]) -> str:
    # Only recognize literal, separate argv; never guess what a shell script does.
    if not argv:
        return "raw"
    cmd, args = Path(argv[0]).name, argv[1:]
    if cmd == "git":
        while args and args[0] in {"--no-pager", "--no-optional-locks", "--literal-pathspecs"}:
            args = args[1:]
        return "diff" if args[:1] == ["diff"] else "raw"
    if cmd == "rg":
        return "matches"
    if cmd in {"pytest", "make", "tsc", "ruff"}:
        return "checks"
    if cmd in {"cargo", "go", "npm", "pnpm", "yarn"} and args and args[0] in {
        "test", "build", "check", "lint", "clippy",
    }:
        return "checks"
    if re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", cmd):
        while args and args[0] in {"-B", "-I", "-s", "-E", "-u"}:
            args = args[1:]
        if args[:2] in (["-m", "pytest"], ["-m", "unittest"]):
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


def _diagnostics(lines: list[str]) -> tuple[Counter[str], list[str]]:
    # Keep causes before warnings when the byte budget clips the middle.
    causes, failures, locations, warnings = (Counter() for _ in range(4))
    summaries = []
    frame = ""
    bullets = set_diff = False
    for index, line in enumerate(lines):
        text = line.strip()
        # A status or exception alone may omit the entire actionable detail.
        # Keep each item separate so --since-log can isolate a new one.
        if bullets and text.startswith("- "):
            causes[text] += 1
            continue
        bullets = False
        if set_diff and (SET_DIFF.match(text) or SET_ITEM.match(text)):
            causes[text] += 1
            continue
        set_diff = False
        if not text:
            frame = ""
            continue
        if match := FRAME.match(line):
            frame = f"{match[1]}:{match[2]}"
        elif EXCEPTION.match(text) or (frame and re.match(r"^[\w.]+:", line)):
            causes[f"{text} | {frame}" if frame else text] += 1
            set_diff = bool(SET_DIFF.match(text))
            frame = ""
        elif CHECK_FAILED.search(text) and index + 1 < len(lines) and lines[index + 1].lstrip().startswith("- "):
            causes[text] += 1
            bullets = True
        elif SUMMARY.search(text):
            summaries.append(text)
        elif WARNING.search(text):
            warnings[text] += 1
        elif DIAGNOSTIC.search(text):
            failures[text] += 1
        elif LOCATION.search(text):
            locations[text] += 1
    found = causes
    for group in (failures, locations, warnings):
        found.update(group)
    return found, summaries[-5:]


def _checks(lines: list[str], previous: bytes | None) -> list[str]:
    found, summary = _diagnostics(lines)
    if previous is not None:
        old, _ = _diagnostics(ANSI.sub("", previous.decode(errors="replace")).splitlines())
        added = found - old
        heading = f"{sum(added.values())} new; {sum((old - found).values())} absent vs prior log"
        return [heading, *added, *summary]
    if not found and not summary:
        return lines
    return [f"{len(found)} distinct diagnostic lines", *found, *summary]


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
