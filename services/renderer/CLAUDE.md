# services/renderer — project JSON + media → MP4 (Node + Remotion)

Compositions are **pure functions of the project JSON**: no network calls, clock, randomness,
storage or console output in `src/` (enforced by the repo guardrails).

## Files

| Path | Role |
|---|---|
| `src/Root.tsx` | Registers the `Project` composition; reads size/fps/duration from `meta`; refuses to render undeclared unsupported features. |
| `src/ProjectComposition.tsx` | Sorts layers by `zIndex`, wraps each in a `<Sequence>` from `startMs`/`endMs`. |
| `src/layers/VideoRegion.tsx` | Video slot: geometry box, optional mask clip, fades, empty-slot placeholder. |
| `src/layers/TextLayer.tsx` | Text layer and its in/out animations. |
| `src/lib/geometry.ts` | `boxAt` (keyframe interpolation + easing), `clipInset` (mask → CSS clip-path). |
| `src/lib/media.ts` | `mediaSrc`: asset uri → loadable source (URL or public-dir file). |
| `src/lib/scramble.ts` | Deterministic "scramble" text decode (hash based, no `Math.random`). |
| `src/lib/time.ts` | `msToFrame`, round half up. MUST match `services/exporter/timecode.py`. |
| `src/lib/matte.ts` | Export overlay: `exportsAsClip` (MUST match `services/exporter/timeline.py`), `holesAt` (visible box ∩ mask, with fade opacity), `transitionOpacity`. |
| `src/lib/transitions.ts` | Motion transitions (`transitionLook`): zoom blur (scale + blur ramp), flash (white overlay peaking at the cut), shape wipe (star/circle clip grown from the centre), grid reveal (tiles in the stored order as one clip path), glitch (six horizontal bands, offsets from a hash of the layer id and frame: deterministic). Pure. |
| `src/lib/blocks.ts` | ADR 0003 blocks: `trackValue` (per-property keyframes, same easing as geometry), `clipAt` (clip shape at a progress; tiles show their first tile at 0), `blockLook` (tracks → transform/opacity/filter CSS, clip path, seeded slices). `NEUTRAL` MUST match `presets.py`. Pure. |
| `src/layers/Blocks.tsx` | Wraps any layer's content in its block look (+ `blend` as mix-blend-mode); used by text (frame-sized box) and shape layers. VideoRegion merges the same look into its inner box. |
| `src/layers/ShapeLayer.tsx` | `shape` layers: solid, gradient or grid lines inside an optional box. |
| `src/lib/support.ts` | What the renderer supports; anything else must be declared in `warnings`. Also the effects → CSS filter mapping (`colorGradeFilter`, `colorCorrectParams`, `effectsFilter`). |
| `src/lib/lib.test.ts` | Vitest unit tests (uses `templates/himachal_v1.json`). |

Types come from `packages/schema/ts/project.ts` (generated — never edit; run `make schema`).

## Commands

```
npm run typecheck        npm test
make setup               # installs packages and explicitly ensures the headless browser
make still FRAME=300     # one frame of the Himachal template → build/
make render              # full MP4 → build/himachal.mp4
make recreate            # template → reference video again, scored (see templates/CLAUDE.md)
npx remotion render src/index.ts Project out.mp4 --props=props.json   # props = {"project": {...}}
```

## Behaviour to keep in mind

- A slot with `source: null` (a template) renders a dashed placeholder with its `slotId`.
- Asset `uri`: http(s) URLs pass through; anything else is a path inside the public dir
  (`--public-dir`, resolved with `staticFile` in `lib/media.ts`) for local renders.
- `music.assetId` pointing at an asset with a `uri` plays as the soundtrack from
  `music.offsetMs` (`trimBefore`); slot videos are muted.
- `geometry` places the footage box with `object-fit`; `mask` only clips it. Do not implement
  a reveal by resizing the box — cover-fit would rescale the footage.
- `slot.source.crop` fits the cropped sub-rectangle of the source to the box (`placeCropped`);
  the asset must carry `width` and `height`.
- Text `position` is the centre of the visible ink: trailing letter-spacing is compensated.
- Supported transitions: `cut`, `fade`, `dip_to_black`. Supported effects: `silhouette_white`,
  `color_grade` as `{look: "cinematic", strength: 0..1}` (a subtle CSS filter set by the
  editor's `set_color_strength`) or as an auto look from the footage grader (`autoLookParams`:
  tone tables + saturation + skin protection, drawn by the inline SVG `LookFilter` in
  `VideoRegion.tsx`; its skin mask `SKIN_RAMPS` MUST match `services/footage/look.py`; checked
  on a real frame, ~1/255), any other params are unsupported; and `color_correct`
  (the footage grader's per-clip correction: an inline SVG `feComponentTransfer` filter in
  `VideoRegion.tsx`, sRGB, referenced as `url(#cc-<layerId>)`; checked against the maths on a
  real frame, mean error about 1/255). Effects are one CSS filter in list order
  (`effectsFilter` in `lib/support.ts`).
- Full-frame Reel features (2026-11-18): transitions `zoom_blur`, `glitch`, `flash`,
  `shape_wipe {shape}`, `grid_reveal {cols, rows, order}` (`lib/transitions.ts`; a fade/dip
  ramp applies only to `fade` and `dip_to_black`); effects `invert {fromMs, toMs}` (a window of
  negative), `grid_lines {cols, rows, color, width}` (SVG over the clip, outside the filters),
  `color_grade` looks `sepia` and `bw` with `strength`; text `style.italic`. VideoRegion draws
  two boxes: the outer one carries the mask and fade, the inner one the effects, the
  transition's clip path, zoom and blur (CSS allows one clip-path per element). Checked on
  real footage (frames of each), unit tested in `lib/transitions.test.ts`.
- **Blocks and presets (ADR 0003) — how every new edit is added.** The renderer draws blocks
  only (tracks, clip, slices, blend, shape layers); presets are expanded into tracks in Python
  (`copycut_schema.presets.expand_presets`) before the JSON gets here. A new edit is a preset
  file, never new code here. Not drawn yet (declared as unsupported): `matte` (one layer shown
  through another) and `path` clips. Checked on real footage with every registry preset and an
  inline preset from the project itself (a spin-in), unit tested in `lib/blocks.test.ts`.
  A clip with any block is baked into the export overlay (`exportsAsClip`).
- Assets with `alpha: true` (cut-out elements, e.g. VP9 WebM with alpha) render transparent.
- Fonts are not bundled yet (TODO in `TextLayer.tsx`): a family renders only if installed on the
  render machine, otherwise it falls back to Noto Sans / sans-serif.
- Adding a schema feature: implement it here AND add a test, or list it in `support.ts` so it
  must be declared as `UNSUPPORTED_EFFECT`.
- Quality bar for final renders is root CLAUDE.md §6 (originals only, tone-map HDR first,
  encode once). `make render-project` stages/tone-maps media before invoking this renderer.
- `overlay: true` in the props renders the editor-export overlay: transparent frame, the
  background drawn as an SVG matte with a hole for every clip-exported region, then text,
  cut-outs and footage with effects as usual. No soundtrack. Compositing it over the normal
  render must give the normal render back (checked: SSIM 0.9998 on the Himachal project).
- Composition width and height always come from project `meta` (the reference's ratio, short
  side 1080); there is no renderer-side override and no way for users to change it.
