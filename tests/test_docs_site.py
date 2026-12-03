from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_docs_site import (
    build_html,
    parse_docs_index,
    parse_latest_changelog,
    parse_version,
)


class DocsSiteTests(unittest.TestCase):
    def test_generated_site_matches_sources(self) -> None:
        version = parse_version((ROOT / "Makefile").read_text(encoding="utf-8"))
        date, sections = parse_latest_changelog(
            (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        )
        docs = parse_docs_index((ROOT / "docs/index.md").read_text(encoding="utf-8"))
        expected = build_html(version, date, sections, docs)
        actual = (ROOT / "docs/site/index.html").read_text(encoding="utf-8")
        self.assertEqual(actual, expected)

    def test_unreleased_changes_are_not_called_release_notes(self) -> None:
        html = build_html("0.1.0", "Unreleased", {"Changed": ["Example"]}, [])
        self.assertIn("<h2>Latest changes</h2>", html)
        self.assertIn("may include changes not yet in a tagged release", html)
        self.assertIn("releases/tag/v0.1.0", html)
        self.assertNotIn("<h2>Latest release notes</h2>", html)


if __name__ == "__main__":
    unittest.main()
