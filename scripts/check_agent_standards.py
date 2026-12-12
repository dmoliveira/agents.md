"""Check the repository's portable Agent Skills layout and discovery contract."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
FIELD_LINE = re.compile(r"([A-Za-z0-9_-]+):(?:[ \t]*(.*))?\Z")
YAML_NUMBER = re.compile(
    r"[+-]?(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9][0-9_]*)(?:[eE][+-]?[0-9]+)?)\Z"
)
BLOCK_SCALARS = {"|", "|-", "|+", ">", ">-", ">+"}
REQUIRED_FIELDS = {"name", "description"}


def _scalar_value(raw: str, path: Path, line_number: int) -> tuple[str, str | None]:
    raw = raw.strip()
    if not raw:
        return "", None
    if raw.startswith('"'):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as error:
            return (
                "",
                f"{path}: invalid quoted scalar on frontmatter line {line_number}: {error.msg}",
            )
        if not isinstance(value, str):
            return "", f"{path}: expected a string on frontmatter line {line_number}"
        return value, None
    if raw.startswith("'"):
        if len(raw) < 2 or not raw.endswith("'"):
            return (
                "",
                f"{path}: unterminated quoted scalar on frontmatter line {line_number}",
            )
        return raw[1:-1].replace("''", "'"), None
    value = raw.split(" #", 1)[0].strip()
    lowered = value.lower()
    if (
        lowered in {"null", "~", "true", "false", ".nan", ".inf", "+.inf", "-.inf"}
        or YAML_NUMBER.fullmatch(value)
        or value.startswith(("[", "{"))
    ):
        return "", f"{path}: expected a string on frontmatter line {line_number}"
    return value, None


def _parse_frontmatter(text: str, path: Path) -> tuple[dict[str, str], list[str]]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, [f"{path}: SKILL.md must start with YAML frontmatter"]

    try:
        end = next(
            index for index in range(1, len(lines)) if lines[index].strip() == "---"
        )
    except StopIteration:
        return {}, [f"{path}: YAML frontmatter is missing its closing ---"]

    values: dict[str, str] = {}
    errors: list[str] = []
    index = 1
    while index < end:
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        if line[0].isspace():
            errors.append(f"{path}: unexpected indented frontmatter line {index + 1}")
            index += 1
            continue

        match = FIELD_LINE.fullmatch(line)
        if not match:
            errors.append(f"{path}: malformed frontmatter line {index + 1}")
            index += 1
            continue

        key, raw = match.group(1), (match.group(2) or "").strip()
        if key in values:
            errors.append(f"{path}: duplicate frontmatter field {key!r}")
            index += 1
            continue

        if key not in REQUIRED_FIELDS:
            index += 1
            while index < end and (
                not lines[index].strip() or lines[index][0].isspace()
            ):
                index += 1
            continue

        if raw in BLOCK_SCALARS:
            block_lines: list[str] = []
            index += 1
            while index < end:
                continuation = lines[index]
                if continuation.strip() and not continuation[0].isspace():
                    break
                if continuation.strip():
                    block_lines.append(continuation.strip())
                index += 1
            separator = " " if raw.startswith(">") else "\n"
            values[key] = separator.join(block_lines).strip()
            continue

        value, error = _scalar_value(raw, path, index + 1)
        if error:
            errors.append(error)
        values[key] = value
        index += 1

    return values, errors


def validate_skill(skill_dir: Path) -> list[str]:
    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return [f"{skill_dir}: missing SKILL.md"]

    try:
        text = skill_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        return [f"{skill_file}: cannot read skill: {error}"]

    metadata, errors = _parse_frontmatter(text, skill_file)
    name = metadata.get("name", "")
    description = metadata.get("description", "")

    if not name:
        errors.append(f"{skill_file}: missing required name")
    elif len(name) > 64:
        errors.append(f"{skill_file}: name exceeds 64 characters")
    elif not SKILL_NAME.fullmatch(name):
        errors.append(
            f"{skill_file}: name must use lowercase letters, digits, and single hyphens"
        )
    elif name != skill_dir.name:
        errors.append(
            f"{skill_file}: name {name!r} must match directory {skill_dir.name!r}"
        )

    if not description.strip():
        errors.append(f"{skill_file}: missing or empty required description")
    elif len(description) > 1024:
        errors.append(f"{skill_file}: description exceeds 1024 characters")

    return errors


def check_repository(root: Path) -> tuple[list[str], int]:
    errors: list[str] = []
    instructions = root / "AGENTS.md"
    if not instructions.is_file():
        return [f"{instructions}: missing or broken AGENTS.md"], 0
    shared = instructions.resolve().parent
    if (root / ".agents").resolve() != (shared / ".agents").resolve():
        errors.append(f"{root}: .agents and AGENTS.md must resolve to the same shared checkout")
    root = shared
    for name in ("docs/execution-contract.md", "scripts/evaluate_efficiency.py"):
        if not (root / name).is_file():
            errors.append(f"{root / name}: missing shared reference")
    skills_root = root / ".agents" / "skills"
    if not skills_root.is_dir():
        return errors + [f"{skills_root}: shared skills directory is missing"], 0

    skill_dirs = []
    for path in sorted(skills_root.iterdir()):
        if path.is_dir():
            skill_dirs.append(path)
        elif path.is_symlink() and not path.exists():
            errors.append(f"{path}: broken skill symlink")
        elif path.is_file() and path.suffix.lower() == ".md":
            errors.append(
                f"{path}: put skills in named directories; root Markdown files are not portable skills"
            )
    if not skill_dirs:
        errors.append(f"{skills_root}: no skill directories found")
    for skill_dir in skill_dirs:
        errors.extend(validate_skill(skill_dir))

    agents_path = root / "AGENTS.md"
    adapter_path = root / "docs" / "agent-tool-adapters.md"
    if ".agents/skills/<name>/SKILL.md" not in agents_path.read_text(
        encoding="utf-8"
    ):
        errors.append(
            f"{agents_path}: must name the canonical .agents/skills/<name>/SKILL.md location"
        )

    if not adapter_path.is_file():
        errors.append(f"{adapter_path}: adapter discovery guide is missing")
    else:
        rows = adapter_path.read_text(encoding="utf-8").splitlines()
        for host in ("OpenCode", "Codex", "Cursor", "Google Antigravity"):
            row = next((line for line in rows if line.startswith(f"| {host} |")), "")
            if ".agents/skills/" not in row:
                errors.append(
                    f"{adapter_path}: discovery matrix must list .agents/skills/ for {host}"
                )

    return errors, len(skill_dirs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="shared checkout or consuming project with AGENTS.md and .agents links",
    )
    args = parser.parse_args()

    try:
        errors, skill_count = check_repository(args.root.resolve())
    except (OSError, RuntimeError, UnicodeError):
        print("error: unreadable instructions, skill tree or shared links", file=sys.stderr)
        return 1
    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"agent standards: ok ({skill_count} portable skills)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
