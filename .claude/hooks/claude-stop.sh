#!/usr/bin/env bash
# Claude Code Stop hook: Claude may not finish a turn while guardrails fail.
# First failure → exit 2 (Claude is told what failed and must fix it).
# If it still fails on the retry, let the turn end but warn the user, to avoid a loop.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
[ -x .venv/bin/python ] || exit 0   # not set up yet (`make setup`)

input="$(cat)"
if out="$(.venv/bin/python scripts/check_guardrails.py 2>&1)"; then
  exit 0
fi
if printf '%s' "$input" | grep -q '"stop_hook_active": *true'; then
  printf '{"systemMessage": "Guardrails still failing — run make guardrails before committing."}\n'
  exit 0
fi
printf '%s\nFix these (or ask the user to approve a guardrails.toml change) before finishing.\n' "$out" >&2
exit 2
