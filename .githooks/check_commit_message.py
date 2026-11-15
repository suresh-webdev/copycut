#!/usr/bin/env python3
"""Conventional Commit validator (COMMIT_CONVENTIONS.md). Used by the git hooks, CI and the
Claude Code commit hook, so the rules live in exactly one place. Stdlib only."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

TYPES = "feat|fix|chore|docs|refactor|test|ci|perf|build|style|revert"
HEADER_RE = re.compile(rf"^({TYPES})(\([a-z0-9._/-]+\))?!?: \S.*$")
MAX_HEADER = 100
ZERO_SHA = "0" * 40
HELP = (
    "Format: <type>(<scope>)!: <subject>\n"
    f"Types: {TYPES.replace('|', ', ')}\n"
    "Rules: see COMMIT_CONVENTIONS.md at the repo root.\n"
)


def validate(message: str) -> str | None:
    """Return the first rule broken by `message`, or None if it is valid."""
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    header = next((line.strip() for line in lines if line.strip()), "")
    if header.startswith(("Merge ", 'Revert "')):
        return None
    if not HEADER_RE.match(header):
        return f"'{header}' is not a valid Conventional Commit header"
    if len(header) > MAX_HEADER:
        return f"header is {len(header)} chars (max {MAX_HEADER})"
    rest = header.split(":", 1)[1]
    if re.search(rf"\b({TYPES})(\([^)]*\))?!?:", rest):
        return "multiple types in one header; split into separate commits"
    subject = rest.strip()
    if subject[:1].isupper() and not subject.split()[0].isupper():
        return "subject must start lowercase (e.g. 'add', not 'Add')"
    if subject.endswith("."):
        return "subject must not end with a period"
    return None


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def check_revs(revs: list[str]) -> list[str]:
    failures = []
    for sha in _git("rev-list", "--no-merges", *revs).split():
        if error := validate(_git("log", "-1", "--format=%B", sha)):
            failures.append(f"  {sha[:9]}  {error}")
    return failures


def _pre_push_revs(lines: list[str]) -> Iterator[list[str]]:
    for line in lines:
        parts = line.split()
        if len(parts) == 4 and parts[1] != ZERO_SHA:
            yield [parts[1], "--not", "--remotes"]


def _report(failures: list[str], what: str) -> int:
    if not failures:
        return 0
    sys.stderr.write(f"{what} rejected: commit messages break the conventions.\n")
    sys.stderr.write("\n".join(failures) + "\n\n" + HELP)
    fix = "git commit --amend (last) or git rebase -i <base> (older)"
    sys.stderr.write(f"Fix with: {fix}\n" if what == "Push" else "Retry with a valid message.\n")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="commit message file (commit-msg hook)")
    group.add_argument("--pre-push", action="store_true", help="read pre-push refs from stdin")
    group.add_argument("--range", help="check every commit in A..B")
    group.add_argument("--title", help="check a single message, e.g. a PR title")
    args = parser.parse_args()

    if args.file:
        error = validate(Path(args.file).read_text("utf-8"))
        return _report([f"  {error}"] if error else [], "Commit")
    if args.title is not None:
        error = validate(args.title)
        return _report([f"  {error}"] if error else [], "Title")
    if args.range:
        return _report(check_revs([args.range]), "Range")
    failures: list[str] = []
    for revs in _pre_push_revs(sys.stdin.read().splitlines()):
        failures += check_revs(revs)
    return _report(failures, "Push")


if __name__ == "__main__":
    sys.exit(main())
