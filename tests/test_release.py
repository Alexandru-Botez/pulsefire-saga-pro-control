"""Version number, changelog and the release-notes tool."""

import contextlib
import importlib.util
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("release_notes", os.path.join(ROOT, "tools", "release_notes.py"))
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

SAMPLE = """# Changelog

## [Unreleased]
- next thing

## [1.1] - 2026-12-05
### Added
- Something new

## [1.0] - 2026-11-28
- First

[Unreleased]: https://example.invalid/compare/v1.1...HEAD
[1.1]: https://example.invalid/releases/tag/v1.1
"""


class ChangelogTests(unittest.TestCase):
    def test_parse_sections(self):
        sections = R.parse_changelog(SAMPLE)
        self.assertEqual([(v, d) for v, d, _ in sections],
                         [("Unreleased", None), ("1.1", "2026-12-05"), ("1.0", "2026-11-28")])
        self.assertEqual(R.notes_for("1.1", sections), "### Added\n- Something new")
        self.assertEqual(R.notes_for("1.0", sections), "- First")           # link definitions left out

    def test_consistent_changelog_has_no_problems(self):
        self.assertEqual(R.problems("1.1", R.parse_changelog(SAMPLE)), [])

    def test_problems_are_reported(self):
        sections = R.parse_changelog(SAMPLE)
        self.assertTrue(R.problems("1.2", sections))                         # no section for it
        self.assertTrue(R.problems("1.0", sections))                         # not the newest release
        self.assertTrue(R.problems("1.1.0", sections))                       # three parts: not MAJOR.MINOR
        self.assertTrue(R.problems("1.1.0", R.parse_changelog(SAMPLE.replace("[1.1]", "[1.1.0]"))))
        undated = SAMPLE.replace("## [1.1] - 2026-12-05", "## [1.1]")
        self.assertTrue(R.problems("1.1", R.parse_changelog(undated)))
        swapped = "## [1.0] - 2026-11-28\n- a\n\n## [1.1] - 2026-12-05\n- b\n"
        self.assertTrue(R.problems("1.0", R.parse_changelog(swapped)))       # not newest first
        self.assertEqual(R.version_key("1.10"), (1, 10))                     # 1.10 comes after 1.9
        self.assertGreater(R.version_key("1.10"), R.version_key("1.9"))
        empty = "## [1.0] - 2026-11-28\n"
        self.assertTrue(R.problems("1.0", R.parse_changelog(empty)))         # no notes


class RepositoryTests(unittest.TestCase):
    def test_version_matches_the_changelog(self):
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            sections = R.parse_changelog(f.read())
        self.assertEqual(R.problems(R.app_version(), sections), [])

    def test_app_shows_the_same_version(self):
        from saga_pro import app
        from saga_pro import version
        self.assertEqual(app.__version__, version.__version__)

    def test_tag_must_match_the_version(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(R.main(["--check"]), 0)
            self.assertEqual(R.main(["v0.1"]), 1)
        self.assertIn("does not match", err.getvalue())


if __name__ == "__main__":
    unittest.main()
