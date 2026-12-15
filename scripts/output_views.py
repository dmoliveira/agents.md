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
LOCATION = re.compile(r"(?<![\w./-])[\w./-]+:\d+(?::\d+)?[: ]")
ISO_TIMESTAMP = re.compile(
    r"(?<![\w./-])\d{4}-\d\d-\d\d[Tt ]\d\d:\d\d:\d\d"
    r"(?:[.,]\d+)?(?:[Zz]|[+-]\d\d:?\d\d)?(?![\w./-]|:\d)"
)
FRAME = re.compile(r'^\s+File "(.+)", line (\d+)')
EXCEPTION = re.compile(r"^(?:[\w.]+(?:Error|Exception|Interrupt)|Exception|SystemExit)(?::|$)")
ACTION_TIME = re.compile(r"\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z ")
SET_DIFF = re.compile(r"^(?:AssertionError: )?Items in the (?:first|second) set but not the (?:second|first):$")
SET_ITEM = re.compile(r"""^(?:b?['"]|\(|frozenset\(|(?:None|True|False|-?\d[\d.eE+-]*)$)""")
CHECK_FAILED = re.compile(r":\s*FAIL(?:ED)?$", re.IGNORECASE)
RECOVERY = re.compile(r"^(?:Partial failure; full log|(?:Truncated|Preview \([a-z-]+\)); full output): \S")
SUMMARY = re.compile(
    r"^(?:Ran \d+ tests?|OK\b|FAILED \((?:failures|errors)=|Tests?:|Test Suites?:|test result:|# (?:tests|pass|fail))"
    r"|(?<!\d)\d+ (?:passed|failed|skipped|errors?)\b", re.IGNORECASE
)


def choose_view(argv: list[str]) -> str:
    # Only recognize literal, separate argv; never guess what a shell script does.
    if not argv:
        return "raw"
    cmd, args = Path(argv[0]).name, argv[1:]
    if cmd == "gh":
        if any(arg.startswith(("--json", "--jq", "--template", "--web", "-q", "-t", "-w")) for arg in args[2:]):
            return "raw"
        if args[:2] == ["pr", "checks"]:
            return "ci"
        if args[:2] == ["run", "view"] and "--log-failed" in args[2:]:
            return "actions"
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


def _diagnostics(lines: list[str], *, frames: dict[str, str] | None = None) -> tuple[Counter[str], list[str]]:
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
        # A clock can look like file:line:column or turn "12:34:56 error"
        # into a test total. Classify without it but keep the original line.
        probe = ISO_TIMESTAMP.sub(" ", text) if ":" in text and "-" in text else text
        if match := FRAME.match(line):
            frame = f"{match[1]}:{match[2]}"
        elif EXCEPTION.match(text) or (frame and re.match(r"^[\w.]+:", line)):
            cause = f"{text} | {frame}" if frame else text
            causes[cause] += 1
            if frame and frames is not None:
                frames[cause] = frame
            set_diff = bool(SET_DIFF.match(text))
            frame = ""
        elif CHECK_FAILED.search(text) and index + 1 < len(lines) and lines[index + 1].lstrip().startswith("- "):
            causes[text] += 1
            bullets = True
        elif SUMMARY.search(probe):
            summaries.append(text)
        elif WARNING.search(text):
            warnings[text] += 1
        elif DIAGNOSTIC.search(text):
            failures[text] += 1
        elif text.startswith("-->") or (":" in probe and LOCATION.search(probe)):
            locations[text] += 1
    found = causes
    for group in (failures, locations, warnings):
        found.update(group)
    return found, summaries[-5:]


def _unittest_reports(lines: list[str]):
    """Group failure ranges by the dashed separator before each unittest footer."""
    starts = []
    unexpected = []
    for i in range(len(lines) - 1):
        # A test's short description may occupy one line under the title.
        if (lines[i] == "=" * 70 and lines[i + 1].startswith(("FAIL: ", "ERROR: "))
                and "-" * 70 in lines[i + 2:i + 4]):
            starts.append(i + 1)
        elif (unexpected or lines[i] == "=" * 70) and lines[i + 1].startswith("UNEXPECTED SUCCESS: "):
            unexpected.append(lines[i + 1])
        elif lines[i] == "-" * 70 and re.match(r"Ran \d+ tests? in ", lines[i + 1]):
            yield list(zip(starts, [s - 1 for s in starts[1:]] + [i])), unexpected, i
            starts.clear()
            unexpected = []
    if starts or unexpected:
        yield [], [], None  # An unfinished traceback must not make an earlier OK look final.


def _unittest_blocks(lines: list[str]) -> list[tuple[int, int]]:
    """Half-open failure ranges from completed unittest reports, in log order."""
    return [block for blocks, _, _ in _unittest_reports(lines) for block in blocks]


def _consistent_verdict(status: str, counts: Counter[str]) -> bool:
    """A clipped report can still contain a complete-looking footer."""
    verdict, _, details = status.partition(" (")
    if verdict not in {"OK", "NO TESTS RAN", "FAILED"} or (verdict == "FAILED") != any(counts.values()):
        return False
    reported = {}
    if status != verdict:
        if not details.endswith(")"):
            return False
        for item in details[:-1].split(", "):
            key, _, count = item.partition("=")
            if (key not in {"failures", "errors", "skipped", "expected failures", "unexpected successes"}
                    or not count.isdecimal() or key in reported):
                return False
            reported[key] = count
    return all(str(counts[key]) == reported.get(key, "0") for key in ("failures", "errors", "unexpected successes"))


def _report_footer(lines: list[str], blocks: list[tuple[int, int]], unexpected: list[str],
                   end: int | None) -> tuple[str, str] | None:
    if end is None or end + 3 >= len(lines) or lines[end + 2]:
        return None
    ran, status = lines[end + 1], lines[end + 3]
    if not re.fullmatch(r"Ran \d+ tests? in \d+(?:\.\d+)?s", ran):
        return None
    counts = Counter("failures" if lines[start].startswith("FAIL: ") else "errors" for start, _ in blocks)
    counts["unexpected successes"] = len(unexpected)
    return (ran, status) if _consistent_verdict(status, counts) else None


def _failure_title(number: int, line: str) -> str:
    # Keep subtest parameters after the repeated qualified method name.
    title = re.sub(r"^((?:FAIL|ERROR): (\w+)) \([^()]+\.\2\)", r"\1", line)
    return f"#{number} {title}"


def _failure_details(body: list[str]) -> tuple[list[str], str]:
    frames = {}
    found, _ = _diagnostics(body, frames=frames)
    found.pop("Traceback (most recent call last):", None)
    return list(found), frames.get(next(iter(found), ""), "")


def _report_details(lines: list[str], start: int, stop: int) -> tuple[list[str], str]:
    """Exclude captured fixture output from a test's own diagnostics."""
    body = []
    for line in lines[start + 1:stop]:
        if line in {"Stdout:", "Stderr:", "=" * 70, "Slowest test durations"}:
            break
        body.append(line)
    return _failure_details(body)


def _failure_page(rows: list[str], details: dict[int, list[str]], start: int, budget: int) -> list[str]:
    title = f"Unittest index ({len(details)}); --failure N"
    # When possible include a single suite's totals. Never attribute the
    # last suite's verdict to a whole batch of reports.
    if len(rows) == len(details) + 3:
        totals = "\n".join(rows[-2:])
        if len((title + "\n" + totals).encode()) <= budget // 2:
            title += "\n" + totals
    return [_numbered_page(title, [rows[i] for i in details], start, budget, kind="failure")]


def _compact_unittest(rows: list[str], details: dict[int, list[str]], locations: set[str]) -> str:
    """Factor a location shared by every primary exception and shorten set headers."""
    common = next(iter(locations)) if len(locations) == 1 else ""
    if common:
        rows[0] += "\nShared location: " + common
    for block in details.values():
        if common:
            block[0] = block[0].removesuffix(" | " + common)
        for i, line in enumerate(block):
            text, separator, location = line.partition(" | ")
            if SET_DIFF.fullmatch(text):
                side = "first" if "in the first set" in text else "second"
                prefix = "AssertionError: " if text.startswith("AssertionError: ") else ""
                block[i] = f"{prefix}{side} only:" + separator + location
    return common


def _expanded(rows: list[str], details: dict[int, list[str]]) -> list[str]:
    result = []
    for index, row in enumerate(rows):
        result.append(row)
        result.extend(details.get(index, ()))
    return result


def _fit_unittest(rows: list[str], details: dict[int, list[str]], locations: set[str], budget: int) -> list[str]:
    """Try full diagnostics, then a compact rendering, then the numbered index."""
    full = _expanded(rows, details)
    if len(details) < 2 or len("\n".join(full).encode()) <= budget:
        return full

    common = _compact_unittest(rows, details, locations)
    compact = _expanded(rows, details)
    if len("\n".join(compact).encode()) <= budget:
        return compact

    # Reserve titles and verdicts first. Keep short causes in their original
    # positions rather than letting one massive exception displace the rest.
    rows[0] = f"Unittest index ({len(details)}); --failure N"
    room = budget - len("\n".join(rows).encode())
    if room < 0 and budget >= 128:
        return _failure_page(rows, details, 1, budget)
    if common:
        header = "\nShared location: " + common
        room -= len(header.encode())
        if room > 0:
            rows[0] += header
    sizes = {i: sum(len(line.encode()) + 1 for line in block) for i, block in details.items()}
    for i in sorted(sizes, key=sizes.get):
        if sizes[i] <= room:
            room -= sizes[i]
        else:
            del details[i]
    return _expanded(rows, details)


def _unittest(lines: list[str], budget: int, *, index_start: int | None = None) -> list[str]:
    """Only standard unittest reports, never unrelated console diagnostics or captured output."""
    def unavailable():
        message = "Unittest report incomplete or unavailable; inspect the full log."
        if index_start is not None:
            raise ValueError(message)
        return [message]

    rows = ["Unittest only"]
    details = {}
    locations = set()
    for blocks, unexpected, end in _unittest_reports(lines):
        footer = _report_footer(lines, blocks, unexpected, end)
        if not footer:
            return unavailable()
        for start, stop in blocks:
            rows.append(_failure_title(len(details) + 1, lines[start]))
            if index_start is not None:
                details[len(rows) - 1] = []
                continue
            details[len(rows) - 1], frame = _report_details(lines, start, stop)
            locations.add(frame)
        rows.extend([*unexpected, *footer])
    if len(rows) == 1:
        return unavailable()
    if index_start is not None:
        return _failure_page(rows, details, index_start, budget)
    if details:
        rows[0] += "; replay with --failure N"
    return _fit_unittest(rows, details, locations, budget)


def format_failure(data: bytes, number: int, budget: int, *, index: bool = False) -> str:
    """Replay exactly one unittest failure. Never fall back to the whole log."""
    if len(data) > MAX_SCAN:
        raise ValueError("failure selection exceeds 4 MiB scan limit")
    lines = ANSI.sub("", data.decode(errors="replace")).splitlines()
    if index:
        if budget < 128:
            raise ValueError("failure index needs at least 128 bytes")
        return "\n".join(_unittest(lines, budget, index_start=number))
    blocks = _unittest_blocks(lines)
    if not 1 <= number <= len(blocks):
        raise ValueError(f"failure #{number} unavailable ({len(blocks)} in completed unittest reports)")
    start, end = blocks[number - 1]
    body = "\n".join(lines[start:end]).rstrip()
    return _clip(f"#{number}/{len(blocks)} {body}".encode(), budget)


def _recovery(lines: list[str], budget: int) -> list[str]:
    """Preserve complete nested log references as text. Never open reported paths."""
    rows = []
    omitted = False
    for line in dict.fromkeys(s for s in lines if RECOVERY.match(s)):
        size = len(line.encode()) + 1
        if size > budget:
            omitted = True
            continue
        rows.append(line)
        budget -= size
    if omitted and (not rows or budget >= len("[log path omitted]\n")):
        rows.append("[log path omitted]")
    return rows


def _extra_checks(other: list[str], room: int, *, crowded: bool = False) -> list[str]:
    """In a crowded report skip oversized diagnostics and defer warnings."""
    rows = []
    for text in other:
        size = len(text.encode()) + 1
        if crowded and WARNING.search(text):
            continue
        if size <= room - 4:  # Reserve a newline and an omission marker.
            rows.append(text)
            room -= size
        elif not crowded:
            break
    if len(rows) < len(other) and (room >= 4 or not crowded):
        rows.append("...")
    return rows


def _row_cost(rows) -> int:
    """UTF-8 space needed for rows adjacent to another section."""
    return sum(len(line.encode()) + 1 for line in rows)


def _short_frames(details: dict[int, list[str]], frames: dict[int, str], space: int,
                  reserve: int, *, nested: bool) -> tuple[dict[int, list[str]], int]:
    """Abbreviate only known locations, never text resembling one inside an exception."""
    for i, frame in frames.items():
        directory, _, name = frame.rpartition("/")
        if len(directory) > len("..."):
            details[i][0] = details[i][0].removesuffix(frame) + ".../" + name
    if nested:
        return details, reserve  # Keep space for independent errors from the outer build.

    # Prefer every primary exception to incidental fixture output if they
    # fit. Never split a multiline set difference.
    primary = {i: block[:1] if frames[i] and not SET_DIFF.match(block[0].partition(" | ")[0])
               else block for i, block in details.items()}
    spare = space - sum(map(_row_cost, primary.values()))
    if spare < 0:
        return details, reserve
    reserve = min(reserve, spare)
    if sum(map(_row_cost, details.values())) > space - reserve:
        return primary, reserve
    return details, reserve


def _mixed_checks(lines: list[str], reports: list, blocks: list[tuple[int, int]], budget: int) -> list[str]:
    heading = f"{len(blocks)} unittest failure blocks; replay with --failure N"
    rows = [heading]
    details = {}
    frames = {}
    outside = []
    last = 0
    for number, (start, end) in enumerate(blocks, 1):
        outside.extend(lines[last:start - 1])
        last = end
        details[number], frames[number] = _failure_details(lines[start + 1:end])
        rows.append(f"#{number} {lines[start].partition(' (')[0]}")
        rows.extend(details[number])
    outside.extend(lines[last:])
    other, summary = _diagnostics(outside)
    paths = _recovery(outside, budget // 2)
    other = [text for text in other if not paths or not RECOVERY.match(text)]
    available = budget - _row_cost(paths + summary)
    room = available - len("\n".join(rows).encode())
    if not paths and (len(blocks) == 1 or room >= _row_cost(other) + 4):
        return [*rows, *_extra_checks(other, room), *summary]

    # Verbose unittest progress repeats the qualified name of each failure.
    # Match the actual titles, not unrelated build steps ending in "... FAIL".
    if any(text.endswith((" ... FAIL", " ... ERROR")) for text in other):
        progress = set()
        for start, _ in blocks:
            kind, _, name = lines[start].partition(": ")
            progress.add(f"{name} ... {kind}")
        other = [text for text in other if text not in progress]

    # When space is tight, give independent errors up to a third of the
    # remaining space, keeping at least one index page for the test report.
    reserve = max(room, min(available - 128, available // 3))
    crowded = reserve > room
    complete = len(blocks) > 1 and all(_report_footer(lines, *report) for report in reports)
    if complete:
        # Reuse the compact index, including captured diagnostics. Only
        # advertise --failure-start for reports the index can actually open.
        titles = [f"{len(blocks)} unittest blocks; --failure N"]
        titles.extend(_failure_title(i, lines[start]) for i, (start, _) in enumerate(blocks, 1))
        locations = set(frames.values())
        if len(locations) > 1 and crowded:
            space = available - len("\n".join(titles).encode())
            details, reserve = _short_frames(details, frames, space, reserve, nested=bool(paths))
    priority = _extra_checks(other, reserve, crowded=crowded)
    available -= _row_cost(priority)
    if available < 1:
        return [*paths, *rows, *summary]
    if complete:
        rows = _fit_unittest(titles, details, locations, available)
    body = _clip("\n".join(rows).encode(), available)
    return [*paths, *priority, *summary, body]


def _checks(lines: list[str], previous: bytes | None, budget: int) -> list[str]:
    # Number only the presentation, never the comparison keys. A rerun may
    # change the order or remove an earlier test without changing the cause.
    reports = list(_unittest_reports(lines)) if previous is None else []
    blocks = [block for group, _, _ in reports for block in group]
    if blocks:
        return _mixed_checks(lines, reports, blocks, budget)
    found, summary = _diagnostics(lines)
    if previous is not None:
        old, _ = _diagnostics(ANSI.sub("", previous.decode(errors="replace")).splitlines())
        added = found - old
        heading = f"{sum(added.values())} new; {sum((old - found).values())} absent vs prior log"
        return [heading, *added, *summary]
    paths = _recovery(lines, budget // 2)
    if paths:
        body = found if found or summary else lines
        return [*paths, *(text for text in body if not RECOVERY.match(text)), *summary]
    if not found and not summary:
        return lines
    return [f"{len(found)} distinct diagnostic lines", *found, *summary]


def _numbered_page(title: str, rows: list[str], start: int, budget: int, *, kind: str = "match") -> str:
    """Fit complete rows, reserving the next ordinal when more remain."""
    if not 1 <= start <= len(rows):
        raise ValueError(f"{kind} start unavailable ({len(rows)} rows)")
    result = bytearray(title.encode())
    for index in range(start - 1, len(rows)):
        line = b"\n" + rows[index].encode()
        more = f"\n[more: --{kind}-start {index + 2}]".encode() if index + 1 < len(rows) else b""
        room = budget - len(result) - len(more)
        if len(line) > room:
            if index == start - 1:
                # A single huge row must not prevent forward progress.
                if room < 8:
                    return _clip(bytes(result) + line + more, budget)
                result.extend(line[:room - 3].decode(errors="ignore").encode() + b"...")
            else:
                more = f"\n[more: --{kind}-start {index + 1}]".encode()
            return (bytes(result) + more).decode()
        result.extend(line)
    return result.decode()


def format_matches(data: bytes, budget: int, *, file: int | None = None, start: int | None = None) -> str:
    """Group literal path:line:text hits in first-seen order. Never open a reported path."""
    if len(data) > MAX_SCAN:
        raise ValueError("match selection exceeds 4 MiB scan limit")
    selecting = file is not None or start is not None
    lines = ANSI.sub("", data.decode(errors="replace")).splitlines()
    groups: dict[str, list[str]] = {}
    for line in lines:
        m = re.match(r"^(.+?):(\d+:.*)$", line)
        if not m:
            if selecting:
                raise ValueError("expected path:line:text matches throughout the log")
            return _clip("\n".join(lines).encode(), budget)
        groups.setdefault(m[1], []).append(m[2])
    if file is not None:
        if not 1 <= file <= len(groups):
            raise ValueError(f"match file unavailable ({len(groups)} files)")
        name = list(groups)[file - 1]
        hits = groups[name]
        title = f"#{file} {name} ({len(hits)} matches)"
        if len(title.encode()) > budget // 2:
            title = _clip(title.encode(), budget // 2)
        return _numbered_page(title, hits, 1 if start is None else start, budget)
    title = f"{len(lines)} matches in {len(groups)} files"
    if not groups and not selecting:
        return _clip(title.encode(), budget)
    samples = [f"#{i} {name} ({len(hits)}): " + " | ".join(hits[:3])
               for i, (name, hits) in enumerate(groups.items(), 1)]
    if len("\n".join([title, *samples]).encode()) > budget:
        # Prefer a path index to two clipped snippets separated by a large gap.
        title += "; --match-file N"
        samples = [f"#{i} {name}:{hits[0].partition(':')[0]} ({len(hits)})"
                   for i, (name, hits) in enumerate(groups.items(), 1)]
    elif any(len(hits) > 3 for hits in groups.values()):
        hint = "; first 3 per file, --match-file N"
        if len("\n".join([title + hint, *samples]).encode()) <= budget:
            title += hint
    return _numbered_page(title, samples, 1 if start is None else start, budget)


DIFF_SAMPLE = 4


def _diff(lines: list[str]) -> tuple[list[str], list[tuple[int, int]]]:
    """Collect the usual preview and locate hunks that hide more changes."""
    rows = []
    partial = []
    header = None
    for index, line in enumerate(lines):
        if line.startswith(("diff --git ", "Binary files ", "rename ", "new file ",
                            "deleted file ", "old mode ", "new mode ")):
            rows.append(line)
            header = None
        elif line.startswith("@@ "):
            header = len(rows), index
            rows.append(line)
        elif header is not None and line.startswith(("+", "-")):
            if len(rows) - header[0] <= DIFF_SAMPLE:
                rows.append(line)
            else:
                partial.append(header)
                header = None
    return rows or lines, partial


def _marked_diff(lines: list[str], rows: list[str], partial: list[tuple[int, int]],
                 offsets: list[int], names: list[str], budget: int) -> bytes:
    """Annotate only verified Git hunks. Reserve a slot for each sign present."""
    # Match the replay index's file numbers and avoid repeating identical paths.
    headings = iter(names)
    for i, line in enumerate(rows):
        if line.startswith("diff --git "):
            rows[i] = next(headings)
    file = 1
    for header, start in partial:
        while start >= offsets[file]:
            file += 1
        last = header + DIFF_SAMPLE
        missing = {"+", "-"} - {line[0] for line in rows[header + 1:last + 1]}
        count = 0
        for index in range(start + 1, offsets[file]):
            line = lines[index]
            if line[0] == "@":
                break
            if line[0] in "+-":
                count += 1
                if line[0] in missing:
                    rows[last] = line
                    missing.clear()
        row = start - offsets[file - 1] + 1
        rows[header] += f" [#{file}@{row}; {count - DIFF_SAMPLE} more]"
    data = "\n".join(rows).encode()
    if len(data) <= budget:
        return data
    # Preserve both signs and the replay target ahead of optional function context.
    for header, start in partial:
        original = lines[start]
        match = HUNK.match(original)
        if match and len(original) > match.end() + 4:
            rows[header] = match[0] + " ..." + rows[header][len(original):]
    return "\n".join(rows).encode()


HUNK = re.compile(r"^@@ (-[0-9]+(?:,([0-9]{1,10}))? \+[0-9]+(?:,([0-9]{1,10}))?) @@")
DIFF_PAIRS = {"---": "+++ ", "old": "new mode ", "rename": "rename to ", "copy": "copy to "}


def _diff_entry(block: list[str]) -> tuple[str, str, int]:
    """Index one Git file section. Check both hunk lengths before reporting totals."""
    name = block[0].removeprefix("diff --git ")
    notes = []
    ranges = []
    pending = ""
    paths = False
    added = removed = old = new = 0
    for row, line in enumerate(block[1:], 2):
        if pending:
            if not line.startswith(pending):
                raise ValueError("incomplete Git diff metadata")
            if pending == "new mode ":
                notes.append(line)
            pending = ""
        elif line.startswith("@@ ") and (match := HUNK.match(line)):
            if old or new:
                raise ValueError("incomplete diff hunk")
            old, new = int(match[2] or 1), int(match[3] or 1)
            ranges.append(f"{row}:{match[1]}")
        elif ranges:
            if line.startswith("+"):
                new -= 1
                added += 1
            elif line.startswith("-"):
                old -= 1
                removed += 1
            elif line.startswith(" "):
                old -= 1
                new -= 1
            elif line != r"\ No newline at end of file":
                raise ValueError("unexpected line in diff hunk")
        elif line.startswith(("--- ", "old mode ", "rename from ", "copy from ")):
            kind = line.partition(" ")[0]
            pending = DIFF_PAIRS[kind]
            if kind == "---":
                paths = True
            else:
                notes.append(line if kind == "old" else kind)
        elif line.startswith(("new file mode ", "deleted file mode ")):
            notes.append(line)
        elif line.startswith("Binary files ") and line.endswith(" differ"):
            notes.append("binary")
        elif not line.startswith(("index ", "similarity index ", "dissimilarity index ")):
            raise ValueError("unexpected Git diff metadata")
    if pending or old or new or " " not in name or (not ranges and (paths or not notes)):
        raise ValueError("incomplete Git file section")
    # Collapse exactly repeated a/PATH b/PATH, even when PATH contains " b/".
    # Retain Git's literal spelling for quoted, renamed and custom-prefixed paths.
    mid = len(name) // 2
    if name.startswith("a/") and name[mid:] == " b/" + name[2:mid] and not {"rename", "copy"}.intersection(notes):
        name = name[2:mid]
    if ranges:
        notes.append(f"+{added} -{removed} | " + "; ".join(ranges))
    return name, " ".join(notes), len(ranges)


def format_diff(data: bytes, budget: int, *, file: int | None = None, hunk: int | None = None,
                start: int | None = None) -> str:
    """Keep fitting samples; index crowded patches and incomplete hunks for replay."""
    if len(data) > MAX_SCAN:
        raise ValueError("diff selection exceeds 4 MiB scan limit")
    if hunk is not None and file is None:
        raise ValueError("diff hunk needs a file number")
    lines = ANSI.sub("", data.decode(errors="replace")).splitlines()
    selecting = file is not None or start is not None
    samples = b""
    if not selecting:
        preview, partial = _diff(lines)
        samples = "\n".join(preview).encode()
        if budget < 128 or (not partial and len(samples) <= budget):
            return _clip(samples, budget)
    first = 1 if start is None else start
    offsets = [i for i, line in enumerate(lines) if line.startswith("diff --git ")]
    offsets.append(len(lines))
    count = len(offsets) - 1
    names = []
    rows = []
    hunks = 0
    try:
        if not count or offsets[0]:
            raise ValueError("expected Git file sections throughout the log")
        for number in range(1, count + 1):
            name, notes, n = _diff_entry(lines[offsets[number - 1]:offsets[number]])
            names.append(f"#{number} {name}")
            rows.append(f"{names[-1]} {notes}")
            hunks += n
    except ValueError:
        if selecting:
            raise
        return _clip(samples, budget)
    if not selecting and len(samples) <= budget:
        samples = _marked_diff(lines, preview, partial, offsets, names, budget)
        if len(samples) <= budget:
            return samples.decode()
    if file is not None:
        if not 1 <= file <= count:
            raise ValueError(f"diff file unavailable ({count} files)")
        rows = lines[offsets[file - 1]:offsets[file]]
        title = f"Diff #{file}/{count}, row {first}"
        if hunk is not None:
            if not 1 <= hunk <= len(rows) or not HUNK.match(rows[hunk - 1]):
                raise ValueError("expected a hunk header at the selected patch row")
            # Keep file-relative coordinates for both jumps and continuations.
            end = next((i for i in range(hunk, len(rows)) if rows[i].startswith("@@ ")), len(rows))
            first = hunk if start is None else start
            if not hunk <= first <= end:
                raise ValueError(f"diff start outside hunk (patch rows {hunk}-{end})")
            del rows[end:]
            title = f"#{file}/{count} hunk@{hunk}"
            if first != hunk:
                title += f", row {first}"
    else:
        if not selecting and count == 1 and hunks <= 1 and not partial:
            return _clip(samples, budget)
        title = f"Files: {count}, hunks: {hunks} (row:-old +new); --diff-file N"
    return _numbered_page(title, rows, first, budget, kind="diff")


def _failed_problems(lines: list[str], end: int) -> str | None:
    """Select a failed JSON report's top-level problems, never its nested checks or stdout."""
    start = next((i for i in range(end - 1, -1, -1) if lines[i].startswith("{")), None)
    if start is None:
        return None
    try:
        report = json.loads("\n".join(lines[start:end]))
    except (ValueError, RecursionError):
        return None
    problems = report.get("problems")
    if (report.get("result") != "FAIL" or not isinstance(problems, list) or not problems
            or report.get("problem_count", len(problems)) != len(problems)
            or not all(isinstance(p, str) and p.strip() for p in problems)):
        return None
    return json.dumps({"result": "FAIL", "problems": problems})


def _action_report(lines: list[str]) -> list[str]:
    """Extract only a complete failed report adjacent to the annotation or Make exit."""
    end = len(lines)
    while end and (not lines[end - 1] or re.fullmatch(r"g?make(?:\[\d+\])?: \*\*\* .+ Error \d+", lines[end - 1])):
        end -= 1
    if not end:
        return []
    tail = [line for line in lines[end:] if line]
    if lines[end - 1].startswith("FAILED ("):
        reports = list(_unittest_reports(lines[:end]))
        if not reports:
            return []
        blocks, unexpected, footer = reports[-1]
        if footer is None or footer + 4 != end or not _report_footer(lines, blocks, unexpected, footer):
            return []
        rows = [lines[footer + 1]]
        details = {}
        locations = set()
        for number, (start, stop) in enumerate(blocks, 1):
            rows.append(_failure_title(number, lines[start]))
            block, frame = _report_details(lines, start, stop)
            locations.add(frame)
            details[number] = block if block and SET_DIFF.match(block[0].partition(" | ")[0]) else block[:1]
        if len(details) > 1:
            _compact_unittest(rows, details, locations)
        return [*_expanded(rows, details), *unexpected, lines[footer + 3], *tail]
    if lines[end - 1].endswith("}") and (problems := _failed_problems(lines, end)):
        return [problems, *tail]
    return []


def _action_context(lines: list[str]) -> list[str]:
    """Keep an adjacent command and the caller of a failing helper, not its whole stack."""
    if report := _action_report(lines):
        return report
    lines = [line for line in lines if line]
    if lines and EXCEPTION.match(lines[-1]):
        frames = []
        for i in range(len(lines) - 2, -1, -1):
            line = lines[i]
            if line == "Traceback (most recent call last):":
                command = lines[i - 1:i] if i and lines[i - 1].startswith("> ") else []
                if len(frames) == 2 and frames[0][0] == frames[1][0]:
                    frames = [(frames[1][0], frames[1][1] + " -> " + frames[0][1])]
                return [*command, lines[-1], *(path + location for path, location in reversed(frames))]
            if len(frames) < 2 and (match := FRAME.match(line)):
                frames.append((match[1], f":{match[2]}{line[match.end():]}"))
    return lines[-3:]


def _actions(lines: list[str], budget: int) -> list[str]:
    """Preview explicit Actions error annotations from gh or a single raw job log."""
    errors, recent = [], []
    scope = None
    for line in lines:
        if not line:
            continue
        # gh run view prepends job and step, while the job API starts at
        # the timestamp. A BOM can precede the timestamp inside each step.
        current = ()
        if not (stamp := ACTION_TIME.match(line)):
            parts = line.split("\t", 2)
            if len(parts) != 3 or not all(parts[:2]) or not (stamp := ACTION_TIME.match(parts[2])):
                return ["Unrecognized Actions output; inspect log.", *lines]
            current = tuple(parts[:2])
            line = parts[2]
        if current != scope:
            if scope is not None and bool(current) != bool(scope):
                return ["Mixed Actions log formats; inspect log.", *lines]
            scope = current
            recent.clear()
        text = line[stamp.end():].rstrip()
        if text.startswith("##[error]"):
            title = [" / ".join(current)] if current else []
            errors.append((title, _action_context(recent), text))
            recent.clear()
        elif text.startswith(("##[group]", "##[endgroup]")):
            recent.clear()
        else:
            recent.append(text)
    if not errors:
        return ["No Actions error annotations; inspect log.", *lines]
    heading = f"Actions error annotations: {len(errors)}"
    if len(errors) == 1:
        title, context, text = errors[0]
        return [heading, *title, *context, text]

    # Don't let head/tail clipping pair one job's name with another's exit.
    # Reserve the annotations before spending space on complete excerpts.
    room = budget - len(heading.encode())
    spare = room - sum(_row_cost([*title, text]) + (4 if context else 0) for title, context, text in errors)
    rows = [heading]
    for i, (title, context, text) in enumerate(errors):
        if context:
            cost = _row_cost(context) - 4
            if cost <= spare:
                spare -= cost
            else:
                context = ["..."]
        block = [*title, *context, text]
        room -= _row_cost(block)
        if room < (4 if i + 1 < len(errors) else 0):
            return [*rows, "..."] if i else [heading, *block]
        rows.extend(block)
    return rows


def _pr_text(value: str) -> str:
    """Keep paths and check names on one line, including untrusted control characters."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError
    return json.dumps(value)


def _pr_oid(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError
    return value


def _pr_check(job: dict) -> tuple[str, str]:
    if job["__typename"] == "CheckRun":
        name = _pr_text(job["name"])
        status = job["status"]
        if status == "COMPLETED":
            status = job["conclusion"]
        elif job.get("conclusion") or status == "SUCCESS":
            raise ValueError
        link = job.get("detailsUrl")
        if status != "SUCCESS" and link:
            name += " " + _pr_text(link)
    elif job["__typename"] == "StatusContext":
        name = _pr_text(job["context"])
        status = job["state"]
    else:
        raise ValueError
    if not re.fullmatch(r"[A-Z_]+", status):
        raise ValueError
    return status, name


def _pr(data: bytes) -> list[str]:
    """Project a gh pr view snapshot, without deduplicating checks or inferring readiness."""
    try:
        pr = json.loads(data)
        number, draft = pr["number"], pr["isDraft"]
        if type(number) is not int or number < 1 or type(draft) is not bool:
            raise ValueError
        state, merge, review = pr["state"], pr["mergeStateStatus"], pr["reviewDecision"]
        if review in ("", None):
            review = "NONE"
        if not all(re.fullmatch(r"[A-Z_]+", field) for field in (state, merge, review)):
            raise ValueError
        rows = [f"PR #{number} {state} draft={draft} merge={merge} review={review}"]
        for ref in ("base", "head"):
            rows.append(f"{ref} {_pr_text(pr[ref + 'RefName'])} {_pr_oid(pr[ref + 'RefOid'])}")
        if pr.get("mergeCommit") is not None:
            rows.append("mergeCommit " + _pr_oid(pr["mergeCommit"]["oid"]))
        checks = pr["statusCheckRollup"]
        if not isinstance(checks, list):
            raise TypeError
        jobs = [_pr_check(job) for job in checks]
        counts = Counter(status for status, _ in jobs)
        summary = ", ".join(f"{count} {status}" for status, count in counts.items())
        rows.insert(1, f"Checks returned: {len(jobs)} ({summary or 'no results'})")
        # A queue of pending jobs must not push a failed job's link off the page.
        failures = {"FAILURE", "ERROR", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "TIMED_OUT", "STALE"}
        for status, name in sorted(jobs, key=lambda job: job[0] not in failures):
            if status != "SUCCESS":
                rows.append(f"{status} {name}")
        if "files" in pr:
            files = pr["files"]
            total = pr.get("changedFiles")
            if not isinstance(files, list) or (total is not None and (type(total) is not int or total < len(files))):
                raise ValueError
            count = str(len(files)) if total is None else f"{len(files)}/{total}"
            rows.append(f"Paths returned: {count}")
            rows.extend(_pr_text(file["path"]) for file in files)
        if "commits" in pr:
            if not isinstance(pr["commits"], list):
                raise TypeError
            rows.append("Commit IDs returned: " + " ".join(_pr_oid(c["oid"]) for c in pr["commits"]))
        if counts["SUCCESS"]:
            rows.append("SUCCESS " + ", ".join(name for status, name in jobs if status == "SUCCESS"))
        return rows
    except (KeyError, TypeError, ValueError, RecursionError):
        return ["Invalid or incomplete gh pr view JSON; inspect the full log."]


def _whole_rows(rows: list[str], budget: int) -> str:
    """Never split a job URL, revision or check row to fit a preview."""
    raw = "\n".join(rows).encode()
    if len(raw) <= budget:
        return raw.decode()
    end = raw.rfind(b"\n", 0, max(0, budget - 3))
    return raw[:end].decode() + "\n..." if end >= 0 else "..."[:budget]


def _ci(lines: list[str], budget: int, *, brief: bool) -> str:
    """Collapse repeated gh pr checks snapshots; a new job URL is a distinct run."""
    def unparsed(message: str) -> str:
        return _clip("\n".join([message, *lines]).encode(), budget)

    order = ("fail", "cancel", "pending", "skipping", "pass")
    jobs: dict[tuple[str, str], tuple[str, str, str]] = {}
    failed = set()
    for line in lines:
        if not line or re.fullmatch(r"Refreshing checks status every \d+ seconds?\. Press Ctrl\+C to quit\.", line):
            continue
        fields = line.split("\t", 4)
        if len(fields) < 4 or not fields[0] or fields[1] not in order:
            # A partial snapshot, transport error or different output format
            # cannot safely be presented as the final state of the checks.
            return unparsed("Unrecognized CI output; inspect log.")
        name, status, elapsed, link = fields[:4]
        key = name, link
        if not link.strip() and key in jobs:
            # Two providers may use the same display name. Without job URLs
            # we cannot distinguish a state update from a different check.
            return unparsed("Repeated CI name without a job URL; inspect log.")
        if status in {"fail", "cancel"}:
            failed.add(key)
        jobs[key] = status, elapsed, fields[4] if len(fields) > 4 else ""
    if not jobs:
        return _clip(b"No CI check rows; inspect log.", budget)
    counts = Counter(status for status, _, _ in jobs.values())
    summary = ", ".join(f"{counts[k]} {k}" for k in order if counts[k])
    noun = "check" if brief and len(jobs) == 1 else "checks"
    rows = [f"Last seen: {len(jobs)} {noun} ({summary})"]
    if brief:
        if not failed and counts["pass"] == len(jobs):
            return _whole_rows(rows, budget)
        earlier = len(failed) - counts["fail"] - counts["cancel"]
        if earlier:
            rows[0] += f"; {earlier} earlier failure/cancel"
    for key, (status, elapsed, detail) in sorted(jobs.items(), key=lambda pair: order.index(pair[1][0])):
        name, link = key
        if brief and status == "pass" and key not in failed:
            continue
        history = " (earlier failure/cancel)" if key in failed and status not in {"fail", "cancel"} else ""
        line = f"{status} {name} {elapsed}{history}"
        if status in {"fail", "cancel", "pending"} or history:
            line += f" {link} {detail}"
        rows.append(line.rstrip())
    return _whole_rows(rows, budget) if brief else _clip("\n".join(rows).encode(), budget)


def format_view(data: bytes, view: str, budget: int, *, fields: list[str],
                previous: bytes | None = None) -> str:
    if view == "diff":
        return format_diff(data, budget)
    if view == "matches":
        return format_matches(data, budget)
    if view == "pr":
        return _whole_rows(_pr(data), budget)
    if view == "json":
        rows = _json_rows(data, fields)
    else:
        lines = ANSI.sub("", data.decode(errors="replace")).splitlines()
        if view in {"ci", "ci-brief"}:
            return _ci(lines, budget, brief=view == "ci-brief")
        elif view == "actions":
            rows = _actions(lines, budget)
        elif view == "unittest":
            rows = _unittest(lines, budget)
        else:
            rows = _checks(lines, previous, budget)
    return _clip("\n".join(rows).encode(errors="replace"), budget)


def _clip(raw: bytes, budget: int) -> str:
    if len(raw) <= budget:
        return raw.decode()
    marker = b"\n...\n"
    if budget <= len(marker):
        return raw[:budget].decode(errors="ignore")
    left = (budget - len(marker)) * 2 // 3
    right = budget - len(marker) - left
    return raw[:left].decode(errors="ignore") + marker.decode() + raw[-right:].decode(errors="ignore")
