#!/usr/bin/env python3
"""Claude Code PreToolUse hook: block `git commit` commands whose message breaks
COMMIT_CONVENTIONS.md, and any use of --no-verify. Rules come from .githooks/."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import re
import shlex
import sys
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "check_commit_message",
    Path(__file__).resolve().parents[2] / ".githooks" / "check_commit_message.py",
)
if _SPEC is None or _SPEC.loader is None:
    raise SystemExit("cannot load .githooks/check_commit_message.py")
ccm = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ccm)

_COMMIT = re.compile(r"\bgit\b[^\n;&|]*\bcommit\b")


def _block(reason: str) -> None:
    sys.stderr.write(f"Commit blocked: {reason}\n{ccm.HELP}")
    sys.exit(2)


def _heredoc_body(msg: str) -> str:
    m = re.match(r"^\$\(cat <<-?\s*['\"]?(\w+)['\"]?\s*\n(.*?)\n\s*\1\s*\n?\)\s*$", msg, re.S)
    return m.group(2) if m else msg


def _messages(segment: str) -> list[str] | None:
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        return None
    msgs: list[str] = []
    for i, t in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if t in ("-m", "--message") and nxt is not None:
            msgs.append(nxt)
        elif t.startswith("--message="):
            msgs.append(t.removeprefix("--message="))
        elif t.startswith("-m") and len(t) > 2 and not t.startswith("--"):
            msgs.append(t[2:])
        elif t in ("-F", "--file") and nxt is not None:
            with contextlib.suppress(OSError):
                msgs.append(Path(nxt).read_text("utf-8"))
    return msgs


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    cmd = data.get("tool_input", {}).get("command", "")
    m = _COMMIT.search(cmd)
    if data.get("tool_name") != "Bash" or not m:
        return
    if "--no-verify" in cmd:
        _block("--no-verify is not allowed.")
    segment = cmd[m.start() :]
    msgs = _messages(segment)
    if msgs is None:
        hd = re.search(r"<<-?\s*['\"]?(\w+)['\"]?\s*\n(.*?)\n\s*\1", segment, re.S)
        msgs = [hd.group(2)] if hd else []
    if msgs and (error := ccm.validate("\n\n".join(_heredoc_body(x) for x in msgs).strip())):
        _block(error)


if __name__ == "__main__":
    main()
