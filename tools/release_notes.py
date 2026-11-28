"""
Keeps the version number, the changelog and release tags in step.

    python tools/release_notes.py --check                 version.py has a dated CHANGELOG section
    python tools/release_notes.py v1.2.0 -o notes.md      that release's notes (the tag must match version.py)

CHANGELOG.md follows https://keepachangelog.com: one "## [x.y.z] - YYYY-MM-DD" section per
release, newest first, below an optional "## [Unreleased]" section.
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import sys
from typing import List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANGELOG = os.path.join(ROOT, "CHANGELOG.md")

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?: - (?P<date>\S+))?\s*$")
LINK_DEF = re.compile(r"^\[[^\]]+\]: \S+\s*$")

Section = Tuple[str, Optional[str], str]        # (version or "Unreleased", date, body)


def app_version() -> str:
    sys.path.insert(0, ROOT)
    try:
        from saga_pro.version import __version__
    finally:
        sys.path.remove(ROOT)
    return __version__


def parse_changelog(text: str) -> List[Section]:
    sections: List[Section] = []
    current: Optional[Tuple[str, Optional[str]]] = None
    body: List[str] = []

    def close() -> None:
        if current is not None:
            sections.append((current[0], current[1], "\n".join(body).strip()))

    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            close()
            current, body = (m.group("version"), m.group("date")), []
        elif current is not None and not LINK_DEF.match(line):
            body.append(line)
    close()
    return sections


def version_key(version: str) -> Tuple[int, int, int]:
    m = SEMVER.match(version)
    if not m:
        raise ValueError(f"not a MAJOR.MINOR.PATCH version: {version!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def problems(version: str, sections: List[Section]) -> List[str]:
    """Everything wrong with `version` against the parsed changelog (empty when all is well)."""
    out: List[str] = []
    if not SEMVER.match(version):
        out.append(f"version.py: {version!r} is not MAJOR.MINOR.PATCH")
        return out
    released = [s for s in sections if s[0] != "Unreleased"]
    for v, date, body in released:
        if not SEMVER.match(v):
            out.append(f"CHANGELOG.md: [{v}] is not MAJOR.MINOR.PATCH")
            continue
        try:
            datetime.date.fromisoformat(date or "")
        except ValueError:
            out.append(f"CHANGELOG.md: [{v}] needs a date like '## [{v}] - 2026-01-31'")
        if not body:
            out.append(f"CHANGELOG.md: [{v}] has no notes")
    keys = [version_key(v) for v, _, _ in released if SEMVER.match(v)]
    if keys != sorted(keys, reverse=True) or len(set(keys)) != len(keys):
        out.append("CHANGELOG.md: releases must be listed newest first, each once")
    if not any(v == version for v, _, _ in released):
        out.append(f"CHANGELOG.md: no '## [{version}] - YYYY-MM-DD' section for version.py's {version}")
    elif released and released[0][0] != version:
        out.append(f"CHANGELOG.md: the newest release is {released[0][0]}, but version.py says {version}")
    return out


def notes_for(version: str, sections: List[Section]) -> str:
    for v, _, body in sections:
        if v == version:
            return body
    raise KeyError(version)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Check the version/changelog, or print a release's notes.")
    parser.add_argument("tag", nargs="?", help="release tag, e.g. v1.2.0")
    parser.add_argument("--check", action="store_true", help="only check version.py against CHANGELOG.md")
    parser.add_argument("-o", "--output", help="write the notes to this file (UTF-8) instead of stdout")
    args = parser.parse_args(argv)
    if not args.check and not args.tag:
        parser.error("give a tag or --check")

    version = app_version()
    with open(CHANGELOG, encoding="utf-8") as f:
        sections = parse_changelog(f.read())
    errors = problems(version, sections)
    if args.tag and args.tag != f"v{version}":
        errors.append(f"tag {args.tag} does not match version.py ({version}): expected v{version}")
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 1
    if args.check:
        print(f"ok: version {version}, changelog section present")
        return 0

    notes = notes_for(version, sections) + "\n"
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as f:
            f.write(notes)
    else:
        sys.stdout.buffer.write(notes.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
