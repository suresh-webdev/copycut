# packages/schema — the project/template contract

The JSON project is the single source of truth (root CLAUDE.md §2.1, §4). Everything else in the
repo reads or writes documents that pass this package.

## Files

| Path | Role |
|---|---|
| `project.schema.json` | **Authoritative** JSON Schema (draft 2020-12). Edit only this. |
| `scripts/generate.sh` | `make schema`: copies the schema into the Python package, regenerates the bindings below. |
| `python/src/aurashot_schema/models.py` | GENERATED Pydantic v2 models. Never edit. |
| `python/src/aurashot_schema/project.schema.json` | GENERATED copy (a test fails if it drifts). |
| `ts/project.ts` | GENERATED TypeScript types used by `services/renderer`. Never edit. |
| `python/src/aurashot_schema/validate.py` | Hand-written cross-field rules the schema cannot express. |
| `python/tests/test_validate.py` | Tests; several use `templates/himachal_v1.json` as the fixture. |

## How to change the schema

1. Edit `project.schema.json`.
2. `make schema` then `.venv/bin/ruff format packages/schema/python/src`.
3. If the change needs a cross-field rule, add it to `validate.py` with a test.
4. Teach `services/renderer` the new field, or it must be reported by `lib/support.ts`.
5. `make check`. CI job `schema-in-sync` fails if generated files are not committed.

Additive optional fields keep `schemaVersion` "1.0". Anything that changes the meaning of an
existing field needs a version bump plus a migration for stored projects.

## Semantics that are easy to get wrong

- **Times** are integer ms. Layers are frame-aligned: `ms = round_half_up(frame * 1000 / fps)`.
  The renderer and exporter convert back with the same rule, so cuts are frame-exact.
- **Keyframes**: `tMs` is relative to the layer's `startMs`, strictly increasing, never beyond
  the layer length. The `ease` on keyframe k governs the segment k → k+1; `hold` keeps k's
  values until k+1.
- **geometry vs mask**: `geometry` places the footage box (cover/contain fit). `mask` is an
  optional animated clip window in OUTPUT-relative units. Use `mask` when a region opens or
  closes without the footage moving; resizing `geometry` would rescale cover-fit footage.
- **Relative units** are fractions of output width/height, so output resolution can change.
- **Text `position`** is the centre of the text box. `sizeRel` is font size / output height.
- **Continuity rule** (hard invariant, §2.3): `slot.source` is one object `{assetId, inMs, outMs}`.
  `validate.py` checks interval length equals the slot length (±1 frame), stays inside the asset,
  and that templates have `source: null`.
- **Warnings** are part of the contract: an effect the renderer cannot reproduce must appear as
  `UNSUPPORTED_EFFECT` with the `layerId`, never be silently approximated.

## Entry points

`validate_project(doc)` raises `ProjectValidationError`; `check_project(doc)` returns a list of
`Issue(code, path, message)`. Every service that accepts a project must call one of them.
