# templates/

Hand-made, verified templates. Each is product content AND an answer key for the analyzer eval.

| File | Style family | Status |
|---|---|---|
| `himachal_v1.json` | black-bg-strips | **Measured** against the reference Reel frame by frame (76 slots, 4 text layers). Generated from `authoring/himachal_v1.py`; four cut-out effects and the font are declared in `warnings`. Details: `CLAUDE.md` in this folder. |

Rules:
- Same schema as projects, `kind: "template"`, every `slot.source` is `null`.
- Must pass `validate_project` (enforced by `packages/schema/python/tests`).
- Must render with zero undeclared unsupported features (enforced by the renderer).
- Only publish once the renderer reproduces it at full quality (CLAUDE.md §2.5).
- Preview: `make still FIXTURE=himachal` renders a frame with empty-slot placeholders.
