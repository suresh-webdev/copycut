# ADR 0001 — The JSON project is the single source of truth

**Status:** accepted · 2026-11-16

## Context
Edits come from many places: hand-made templates, the reference analyzer, auto/style mode, the
guided editor, and text commands through an LLM. If any of these wrote video, timelines or app
state directly, they would drift apart and the AI would be impossible to evaluate.

## Decision
- One versioned JSON Schema (`packages/schema/project.schema.json`) describes projects AND
  templates (a template is a project with `kind: "template"` and empty slot sources).
- Typed bindings are generated (`make schema`): Pydantic (Python), TypeScript (renderer),
  Kotlin (Android, later). Generated files are committed and never hand-edited.
- Cross-field rules the schema can't express (continuity, timing, references) live in
  `aurashot_schema.validate`. Every service validates before accepting a project.
- The renderer and exporters are pure functions of the JSON + media.
- AI components only read and write this JSON (via validated operations).

## Consequences
- Schema changes require: schema update → regenerate → migration for old projects → tests.
- Hand-made templates double as eval answer keys for the analyzer.
- The continuity rule is enforced structurally (one `{assetId, inMs, outMs}` per slot) and
  semantically (interval length == slot length, inside asset duration), with tests.
