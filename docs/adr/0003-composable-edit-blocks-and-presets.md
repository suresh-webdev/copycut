# ADR 0003 — Composable edit blocks and data presets

**Status:** accepted · 2026-11-18

## Context
Every new edit seen on a reference Reel has added a schema enum value, renderer code and an
analyzer detector: `zoom_blur`, `glitch`, `flash`, `shape_wipe`, `grid_reveal`, `invert`,
`grid_lines`, sepia/bw looks (commits 080967c..5f8b2d9). Users will upload their own reference
Reels and templates with edits we have never seen. Adding code per edit does not scale and makes
every new template wait for a release.

Most Reel edits are combinations of a few visual operations: move/scale, opacity, a filter, a
shape that reveals, one layer shown through another, a blend. Those operations are finite; the
combinations are not.

## Decision

### 1. A fixed set of blocks (schema + renderer, implemented once)
Every layer (`video_region`, `text`, and a new `shape` layer) may carry:

- `tracks`: one keyframe list per PROPERTY, `{prop: [{tMs, v, ease}]}` (`tMs` relative to the
  layer start, `ease` as today, `hold` for steps). Each property has a neutral value that holds
  wherever a track has no say. Properties:

  | Group | Properties (neutral) | Replaces / enables |
  |---|---|---|
  | transform | `x`, `y` offsets (0), `scale` (1), `rotate` deg (0), `anchorX`, `anchorY` (0.5) | zoom in/out, whip, slide, push, a growing picture-in-picture |
  | opacity | `opacity` (1) | fade, dip, flash (on a white `shape` layer) |
  | filter | `blur` px at 1080 (0), `brightness` (1), `contrast` (1), `saturate` (1), `hue` deg (0), `invert` (0), `sepia` (0), `grayscale` (0) | zoom_blur's blur, negative flashes, sepia/bw looks |
  | clip | `clipProgress` 0..1 (1 = fully shown) | wipes, star wipe, tile reveals |
  | slices | `sliceAmount` 0..1 (0) | glitch |

- `clip`: the static shape `clipProgress` opens: `rect` (with `dir` left/right/up/down/centre),
  `roundRect`, `ellipse`, `star`, `polygon` (points), `path` (SVG path), `tiles`
  (`cols`, `rows`, `order`); centre `cx`, `cy`.
- `slices`: `{count, seed}` (offsets from a hash of seed + frame: deterministic).
- `matte`: `{layerId, mode: alpha / luma / inverse}`: show this layer only through another one
  (image-filled text, text behind the subject, cut-outs).
- `blend`: `normal / screen / multiply / overlay / add / lighten / darken / difference`.

`shape` layer: `solid`, `gradient` or `grid` (lines) fill, with the same tracks: a white flash is a
white `shape` with an `opacity` track; grid lines are a `grid` shape.

Two presets may write the same property on one layer in different time windows (a zoom in at
the start, a zoom out at the end); overlapping windows on one property are refused
(`PRESET_OVERLAP`).

`color_correct` and the data-driven `color_grade` auto looks stay as they are (they are already
parameters, not code per look).

### 2. Named edits are presets (data)
A preset is a JSON file in `packages/schema/python/src/copycut_schema/presets/` (shipped with the package) (and may also be defined inline in a
template's `presets` map): a name, its parameters with ranges and defaults, and the tracks it
writes, with times as fractions of the preset's window and `{param}` placeholders. Example
(`zoom_blur` in):

```json
{"name": "zoom_blur", "params": {"strength": {"min": 0, "max": 1, "default": 1}},
 "writes": {"scale": [{"t": 0, "v": "1 + 0.25*{strength}"}, {"t": 1, "v": 1}],
            "blur":  [{"t": 0, "v": "14*{strength}"},        {"t": 1, "v": 0}]}}
```

A layer records what was applied: `presets: [{name, params, fromMs, toMs, side: in/out}]`.
That list is the editable source (the guided editor and text commands change presets, never
raw tracks); the tracks are DERIVED from it by one function, `copycut_schema.expand_presets`
(Python, pure, small expression language: numbers, params, + - * /, min/max), run after every
operation like `refresh_upscale_warnings` is today. Hand-written tracks (no preset) are allowed
and kept as they are.

The renderer only ever reads tracks: it never expands presets, so there is one implementation.
A new edit = a new preset file (or an inline preset in a user template) and no code.

### 3. The analyzer fits blocks
Analysis by synthesis (root CLAUDE.md §5.1) over the blocks: per clip and per boundary, fit
`transform` (motion), `opacity` and `filter` (brightness/colour change over time), `clip` (moving
edges, shapes, tiles), `matte` (cut-outs), then re-render and measure the residual. A fit that
equals a preset's expansion is recorded as that preset (editable); the rest stays as raw tracks;
a residual the blocks cannot explain is an `UNSUPPORTED_EFFECT` warning. Today's detectors
(`effects.py`, `grid.py`, region pops, insets, the text paths) become fast paths that emit blocks.

### 4. Migration
`schemaVersion` 1.1. Every existing transition/effect type maps to a preset with the same look:
`fade`, `dip_to_black`, `zoom_blur`, `glitch`, `flash`, `shape_wipe`, `grid_reveal`, `invert`,
`grid_lines`, `silhouette_white`, `zoom_in/out`, sepia/bw looks; `italic` stays a text style.
A migration rewrites 1.0 projects; a frame-by-frame test proves identical renders. 1.0 enums are
then removed from the schema (a major bump on the schema package only, no app-visible change).

### 5. Export
The exporter decides per layer from its tracks: no tracks, or only `opacity` ramps at the ends
(a dissolve), → a real timeline clip; anything else → baked into the transparent overlay.
`text.txt` lists each layer's presets by name.

## Consequences
- New edits from user templates need no release: presets travel as data; the renderer and
  exporter already understand their blocks.
- One renderer path per block instead of per effect; `VideoRegion.tsx` gets smaller.
- Presets are pure data, so they are safe to accept from users: the expression language has no
  calls, loops or I/O; values are range-checked by `validate.py`.
- Cost: one migration, an expression evaluator (~100 lines), the `shape` layer type, and
  re-expressing today's eight renderer features as presets.
- Not covered (still code if ever needed): particles, 3D, optical-flow speed ramps, warps.

## Checkpoints
- `make check`, `make guardrails`, `make eval` pass; Himachal `make recreate` SSIM unchanged.
- Every current feature renders pixel-identically from its preset (frame test per feature).
- A new edit (not in the registry) added as a preset file only — no code — renders.
- The analyzer's v1-v5 templates are expressed in blocks/presets and their structure renders
  match today's.
