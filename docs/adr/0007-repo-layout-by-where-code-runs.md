# ADR 0007 — Repository layout by where the code runs

**Status:** accepted · 2026-11-19 (chosen by the product owner)

## Context
ADR 0002 grouped code by kind (`services/`, `packages/`, `apps/`). With ADR 0006 only one part
is deployed (the API), the analyzer and evals are tools we run ourselves, and the matching,
render and export logic is the reference the phone app is ported from. Grouped by kind, the
deployable server was mixed in with code that never ships, which made deployment unclear.

## Decision
Top-level folders say where the code runs:

| Folder | Runs | Contents |
|---|---|---|
| `server/` | deployed (the only thing that is) | `api/` — sign-in, templates, later payments |
| `studio/` | by us, never deployed | `analyzer/` (reference Reel → template), `eval/` (quality benchmarks) |
| `engine/` | locally today; the reference the phone port must match | `footage/`, `renderer/`, `exporter/`, `assistant/` |
| `apps/` | on the user's phone | `android/` |
| `packages/` | shared | `schema/`, `media/` |

`templates/`, `docs/`, `infra/`, `scripts/` stay. `guardrails.toml [layout]` lists each group's
approved parts; adding a part to any group still needs an ADR. Python package names
(`copycut_api`, …) are unchanged, so imports did not move; only paths did.

## Consequences
- A deployment builds `server/` plus `packages/schema` and the published `templates/` — nothing
  else.
- Historical ADRs keep the old paths they were written with.
- Moved with history (`git mv`); every path reference, the editable installs and the eval
  repo-root lookups were updated; all checks pass.
