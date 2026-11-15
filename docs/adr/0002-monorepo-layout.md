# ADR 0002 — Monorepo layout and shared packages

**Status:** accepted · 2026-11-16

## Decision
Single repo with the layout in CLAUDE.md §3, plus one addition:

- `packages/media` (`aurashot_media`): the ffprobe gate + limits for untrusted media. Both the
  analyzer and the footage service need identical validation, so it lives in one place.

Each Python package/service has its own `pyproject.toml` (deployable independently). Root
`pyproject.toml` holds shared tool config only (ruff, mypy, pytest). Local dev installs all of
them editable into one `.venv` via `requirements-dev.txt`.

Time conversion (ms → frame, round half up, exact NTSC rationals) is implemented twice — in
`services/exporter/timecode.py` and `services/renderer/src/lib/time.ts` — with the same test
vectors, so renders and exported timelines cut on identical frames.
