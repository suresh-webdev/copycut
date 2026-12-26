# packages/schema — the project/template contract

The JSON project is the single source of truth (root CLAUDE.md §2.1, §4). Everything else in the
repo reads or writes documents that pass this package.

## Files

| Path | Role |
|---|---|
| `project.schema.json` | **Authoritative** JSON Schema (draft 2020-12). Edit only this. |
| `scripts/generate.sh` | `make schema`: copies the schema into the Python package, regenerates the bindings below. |
| `python/src/copycut_schema/models.py` | GENERATED Pydantic v2 models. Never edit. |
| `python/src/copycut_schema/project.schema.json` | GENERATED copy (a test fails if it drifts). |
| `ts/project.ts` | GENERATED TypeScript types used by `engine/renderer`. Never edit. |
| `python/src/copycut_schema/validate.py` | Hand-written cross-field rules the schema cannot express. |
| `python/src/copycut_schema/needs.py` | `slot_needs`: what footage a slot needs (ADR 0004, below). Pure. |
| `python/src/copycut_schema/operations.py` | Editor operations (`apply_operation`). Pure and re-validated; the single implementation used by the API, editors and later text commands. |
| `python/tests/test_validate.py` | Tests; several use `templates/himachal_v1.json` as the fixture. |

## How to change the schema

1. Edit `project.schema.json`.
2. `make schema` then `.venv/bin/ruff format packages/schema/python/src`.
3. If the change needs a cross-field rule, add it to `validate.py` with a test.
4. Teach `engine/renderer` the new field, or it must be reported by `lib/support.ts`.
5. `make check`, and commit the regenerated files with the schema change.

Additive optional fields keep `schemaVersion` "1.0". Anything that changes the meaning of an
existing field needs a version bump plus a migration for stored projects.

## Semantics that are easy to get wrong

- **`music.offsetMs`** (default 0): the point in the music asset that plays at project time 0.
  Beats and sections are in PROJECT time. Must be inside the song (`MUSIC_OFFSET`).

- **Times** are integer ms. Layers are frame-aligned: `ms = round_half_up(frame * 1000 / fps)`.
  The renderer and exporter convert back with the same rule, so cuts are frame-exact.
- **Keyframes**: `tMs` is relative to the layer's `startMs`, strictly increasing, never beyond
  the layer length. The `ease` on keyframe k governs the segment k → k+1; `hold` keeps k's
  values until k+1.
- **geometry vs mask**: `geometry` places the footage box (cover/contain fit). `mask` is an
  optional animated clip window in OUTPUT-relative units. Use `mask` when a region opens or
  closes without the footage moving; resizing `geometry` would rescale cover-fit footage.
- **Cut-out layers**: a `video_region` with `cutout` draws only a matted subject. Its source
  must be an asset with `alpha: true`. `cutout.continues` names the slot whose footage it
  belongs to; when both are filled, `validate.py` requires the same original footage
  (`asset.derivedFrom`) at the same source-to-timeline offset (`CUTOUT_CONTINUITY`), so a
  cut-out can never be stitched from another clip. Optional `cutout.subjectBox` `{x, y, w, h}`
  (output-relative, added 2026-11-24, additive: no version bump) is where the reference's
  subject was on screen at the cut-out's start; the footage matcher only cuts out a subject
  about as tall (`[describe.labels] subject_scale_min`), so the effect reads as in the original.
- **Same clip** (`slot.sameClipAs`, added 2026-12-25 with approval, additive: no version bump):
  the slotId of the FIRST shot the reference took from the same clip (a return to it, or another
  cut inside it). `validate.py` (`SAME_CLIP_LINK`): the named slot exists, is not a cut-out, is
  not the slot itself and carries no link of its own (one level, so a group has one first shot).
  A linked shot that is on screen inside the first shot's time is a window onto the same picture
  (v7's four strips): the matcher gives it the first shot's clip, moment and crop.
  It is a wish for the matcher, not a rule on filled projects: a user's swap may break it. The
  renderers and the exporter ignore it.
- **Matte frames** (ADR 0009, added 2026-11-28 with approval, additive: no version bump): an
  `alpha: true` video asset may carry `matteFrames: {count, fps}` instead of being a playable
  alpha video. Its `uri` is then a FOLDER of lossless 8-bit greyscale PNGs named `000000.png`,
  `000001.png`, ... (white = subject); frame i is the matte at time i / fps of the asset. The
  colour is the `derivedFrom` clip at the same time + `offsetMs`, so no copy of the user's pixels
  is stored. `validate.py` (`MATTE_FRAMES`): needs `alpha`, a `derivedFrom` that is an original
  video (never another matte), and count / fps equal to `durationMs` within one frame. Both
  renderers draw it; the server's preview / render staging and the exporter still expect the
  VP9-alpha video the computer path writes.
- **Relative units** are fractions of output width/height, so output resolution can change.
- **Canvas is locked.** `meta.width/height` take the reference's aspect ratio (short side 1080)
  when the template is made. No operation may change them — `apply_operation` rejects it with
  `CANVAS_LOCKED` — because reflowing a layout designed for one ratio breaks it. User footage of
  any ratio is cover-fit (and reframed with `set_crop`) inside its region instead.
- **Text `position`** is the centre of the text box. `sizeRel` is font size / output height.
  Optional `style.scaleY` (added 2026-11-26 with approval, additive: no version bump) stretches
  the letters vertically about that centre, so the ink is sizeRel x scaleY tall: lettering drawn
  taller than any face (v6's lyrics 1.55-2.10, v14's BROOKLYN 1.30). `text_box` (`needs.py`),
  `cutout_context._ink_box`, the analyzer's text rows and Android's `maxTextSize` use it;
  `set_text_style` keeps it (the editor cannot change it).
- **Text `style.outlineRel`** (added 2026-12-26 under the owner's standing go-ahead, additive: no
  version bump): the letters are drawn as their outline only, this wide (a fraction of output
  height, centred on the letters' edge, at most 0.05), in the text's colour, with no fill. For a
  title that still reads as an outline over a subject standing in front of it: the title, the
  cut-out, then a copy of the title with `outlineRel` on top (v22). Drawn by both renderers.
- **A text drawn twice** (a glow under it: v23's shout; an outline over it: v22's title) is two
  text layers with the same words, position and time. `edit_text` on either changes both, and
  `set_text_style` carries each changed field to the copy where the two shared its value (a
  glow of another colour keeps its colour): `operations._drawn_again`. The app still lists both.
- **`blend: "difference"`** (added 2026-12-26 under the owner's standing go-ahead, additive: no
  version bump): the layer shows the difference between its colour and the picture under it, so
  white letters show that picture's negative (v6's MY, Minds, AWAKE, I, FEEL, SO). The web
  renderer draws it as CSS `mix-blend-mode: difference`.
- **Text `pin`** (corner pin; added 2026-12-26 under the owner's standing go-ahead, additive:
  no version bump; text layers only): `{rect: {x, y, w, h}, keyframes: [{tMs, corners, ease}]}`
  in output-relative units. The part `rect` of the frame (normally the text's own ink box, as
  it would be drawn without the pin) is drawn onto the four `corners` (top-left, top-right,
  bottom-right, bottom-left), in perspective: lettering lying on a road or a wall (v23).
  Corners move between keys as geometry does and hold outside them. The pin places the text;
  tracks, clip and filters then act on the pinned picture. `check_blocks`: keys forward and
  inside the layer (`TRACK_ORDER`), each key's corners a convex quadrilateral (`PIN_SHAPE`).
  `text_box` is the box round all its corners; the analyzer keeps a pinned text's rows in
  its reference crops; the renderer does not use a pinned text as a matte.
- **Continuity rule** (hard invariant, §2.3): `slot.source` is one object `{assetId, inMs, outMs}`.
  `validate.py` checks interval length equals the slot length (±1 frame), stays inside the asset,
  and that templates have `source: null`.
- **Stabilization** is an optional cover-fit source track. `zoom` is constant and each `dx`/`dy`
  moves the crop centre by a fraction of the original source width/height. Keys are linear in
  layer time and start at `tMs: 0`. A trim keeps the matching section of the track. Changing the
  footage interval or crop clears the track when its original framing no longer applies.
- **Warnings** are part of the contract: an effect the renderer cannot reproduce must appear as
  `UNSUPPORTED_EFFECT` with the `layerId`, never be silently approximated.
- **`color_correct`** effect (set by the footage grader, `engine/footage/grade.py`): params
  exactly `{gains: [r, g, b], scale, offset, gamma}`, per channel
  `out = clamp(in * gain * scale + offset) ** gamma` on sRGB values. At most one, and it must be
  the FIRST effect (`COLOR_CORRECT`): it is the neutral starting point the look and any other
  effect build on. Bounds in `validate.py` are safety limits only (gain/scale/gamma 0.5-2,
  offset ±0.5); the renderer refuses anything else as unsupported.
- **Auto looks**: a `color_grade` whose `look` is in `AUTO_LOOKS` (`validate.py`; written by
  `engine/footage/look.py`) must carry exactly `{look, strength 0-1, curves: {r, g, b}
  (2-64 values 0-1 each), saturation 0.5-1.5, skinProtect 0-1}` (`COLOR_GRADE`). The numbers
  are the look, so the renderer needs no look definitions. It comes right after `color_correct`.
- **UPSCALE** warnings are derived, never hand-written: `refresh_upscale_warnings` recomputes
  them (same cover/contain + crop maths as the renderer, largest box over time) after every
  operation and after footage matching. Threshold `MAX_UPSCALE` = 1.25 (root CLAUDE.md §6).
  It needs `asset.width/height` as shown upright (`copycut_media.probe` applies rotation).

## Schema 1.1 (ADR 0003): no per-type edits

`schemaVersion` is "1.1". There are no `transitionIn` / `transitionOut` fields and `effects` holds
colour only (`color_correct`, `color_grade`). Every other edit is a preset (below). 1.0 documents
are turned into 1.1 by `copycut_schema.migrate` where they enter (the API, the matcher, the
analyzer writes 1.1 itself). `style.italic` on text is a plain style field.

## Blocks and presets (ADR 0003) — the way to add any new edit

Edits are data. Do NOT add a new effect/transition enum value or renderer code for a new edit:
write a preset.

- **`tracks`** on any layer (`video_region`, `text`, `shape`): one keyframe list per property,
  `{prop: [{tMs, v, ease}]}`. Properties and their neutral values / ranges: `NEUTRAL` and
  `RANGE` in `presets.py` (transform `x y scale rotate anchorX anchorY`, `opacity`, filters
  `blur brightness contrast saturate hue invert sepia grayscale`, `clipProgress`,
  `sliceAmount`). Before the first and after the last key a track holds that key's value.
- **`clip`** (the shape `clipProgress` opens: rect with `dir`, roundRect, ellipse, star,
  polygon, path, tiles with `order`), **`slices`** `{count, seed}`, **`matte`** `{layerId, mode}`,
  **`blend`**.
- **`shape` layer**: `fill` solid / gradient / grid inside an optional `geometry` box.
- **Presets**: `copycut_schema/presets/<name>.json` (the registry) or a template's own
  `presets` map (overrides the registry). `{description, params: {p: {min, max, default}},
  writes: {prop: [{t 0..1, v number-or-expression, ease}]}}`. Expressions: numbers, `{param}`,
  `+ - * /`, unary minus, parentheses, `min`, `max` — nothing else parses (`evaluate`), so a
  user's preset is as safe as numbers.
- **`presets` on a layer** `[{name, params, fromMs, toMs}]` is the editable source;
  `expand_presets(doc)` regenerates every preset-driven property's track (neutral hold before the
  first window, `hold` between windows). A property is either preset-driven or hand-written.
  `validate.py` (via `presets.check_blocks`): `TRACK_ORDER`, `TRACK_RANGE`, `BLOCK_MISSING`
  (clipProgress needs a clip, sliceAmount needs slices), `CLIP_PARAMS`, `UNKNOWN_LAYER` (matte),
  `UNKNOWN_PRESET`, `PRESET_PARAMS`, `PRESET_WINDOW`, `PRESET_OVERLAP` (one property, overlapping
  windows), `PRESET_EXPRESSION`, `PRESET_STALE` (stored tracks differ from their expansion).
- **Migration** `copycut_schema.migrate.migrate(doc)` (pure, returns a copy): 1.0 → 1.1. Every
  1.0 transition/effect type becomes presets + blocks (table in `migrate.py`); a 1.0 flash or
  grid becomes a white / grid `shape` layer right above its clip. Compared frame by frame on
  real footage: identical, except the flash (per-ms vs per-frame ramp, 45 dB) and grid lines
  during a fade (their own layer now, 42-50 dB on the line pixels).
- Status (2026-11-18): schema, expansion, validation, registry, renderer, migration, preset
  operations. Projects become 1.1 where they enter: the API (`POST /v1/projects`), the analyzer
  (its output) and the footage matcher (the template it loads). The exporter keeps a clip whose
  only block is an opacity track (a fade) as a real clip. Next (roadmap §0.5): the analyzer
  emitting blocks itself, then removing the 1.0 types.

## Slot needs and roles (ADR 0004) — `needs.py`

`signature.role` (optional: opener, establishing, detail, people, action, transition, closer) and
`signature.needs` (optional `{subject: {kind, separable}, keepClear: [box]}`) say what footage a
slot needs. `slot_needs(doc, layer)` merges `signature.needs` with what the slot's edits imply,
so derived needs never drift from the edits: a cut-out continuing the slot → a separable subject
of the cut-out's kind; text drawn in front while the slot is on screen → its box (estimated from
characters, font size and letter spacing, with a margin; text layers store no box) as a
`keepClear` area in the slot box's 0-1 units (box at the slot's start). The footage matcher scores
windows against these needs. Additive optional fields: no version bump, no migration. When a chosen clip cannot serve an edit, the edit adapts and the project carries an `EDIT_ADAPTED` warning on the slot's layer, in plain words (the footage matcher drops a cut-out whose clip has no subject to cut out).

## Editor operations (`operations.py`)

All take `layerId` like the older ones (layers and slots are 1:1). Each result is re-validated.

- **snap_to_beat** `{layerId}`: moves the cut at the END of this clip to the nearest
  `music.beatsMs` beat, rounded to a whole frame. The cut is shared with the next clip on the
  same track (non-cut-out region, same `zIndex`, starting where this one ends); this clip's
  `outMs` and the next one's `inMs` move with it, so every moment shows the same footage and
  linked cut-outs stay continuous. Both clips' own keyframes are stretched to their new length.
  Errors: `NO_BEATS`, `NO_NEXT_CLIP`, `ALREADY_ON_BEAT`, `OUT_OF_RANGE` (< 1 frame or footage).
- **reorder_slots** `{layerIds}`: the footage of `layerIds[k]` moves to the k-th of those clips in
  timeline order (timing and layout stay the template's). Each interval keeps asset and `inMs`
  and takes its new slot's length. Linked cut-outs stay with their slot: moved to the new
  footage's moment when their matted asset derives from it, otherwise emptied.
- **add_clip** `{assetId, inMs, outMs}`: appends `added_NN`, a full-frame cover clip with a cut,
  after `meta.durationMs` (length rounded to whole frames) and extends `durationMs`.
- **set_color_strength** `{layerId | "all", strength 0..1}`: sets
  `color_grade {look: "cinematic", strength}` first in the clip's effects (and its cut-outs'),
  right after a `color_correct` if there is one; 0 removes it. A clip that has an auto look
  keeps it: only its `strength` changes, and 0 keeps it at identity so it can come back. The look is defined in `engine/renderer/src/lib/support.ts`.
- **use_template_section** `{section}` (`sections.py`): keeps the layers overlapping the
  section (start → next section or the end), trims them exactly at both ends and moves them to
  start at 0. Trimming is refused (`SECTION_SPLITS_ANIMATION`) when a box/mask animation, a
  fade (in or out) or a text in/out animation crosses a cut. An entrance that already finished
  before the start becomes `cut`/`in: none`; an exit that would only begin after the end is
  dropped (`cut`/`out: none`), because the renderer anchors exits to the layer's END. `music.offsetMs` advances by the section start; beats, `startBeat`/
  `endBeat` and sections move into the new timeline.

When an operation shortens a slot, its `signature.minContinuousMs` is capped to the new length.

**Presets in the editor** (ADR 0003, `preset_ops.py`): `set_transition` `{cut | fade | dip_to_black}`
writes / removes a `fade_in` / `fade_out` preset at that end (other kinds: `apply_preset`).
**apply_preset** `{layerId, name, params?, fromMs?, toMs?}` or `{layerId, name, side, durationMs}`
puts any preset (registry or the project's own) on any layer; **remove_preset** `{layerId, name}`.
Every operation then re-expands presets (`expand_presets`); a layer whose length changed
(snap_to_beat) has its windows stretched like its keyframes (an exit stays at the end).
`use_template_section` moves windows and hand tracks with a trimmed head, drops windows that
finished before the cut or start after the end, keeps a held look (constant preset) clipped,
and refuses an animation across the cut (`SECTION_SPLITS_ANIMATION`).

## Entry points

`validate_project(doc)` raises `ProjectValidationError`; `check_project(doc)` returns a list of
`Issue(code, path, message)`. Every service that accepts a project must call one of them.
