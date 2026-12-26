# engine/renderer — project JSON + media → MP4 (Node + Remotion)

Compositions are **pure functions of the project JSON**: no network calls, clock, randomness,
storage or console output in `src/` (enforced by the repo guardrails).

## Files

| Path | Role |
|---|---|
| `src/Root.tsx` | Registers the `Project` composition; reads size/fps/duration from `meta`; refuses to render undeclared unsupported features. |
| `src/ProjectComposition.tsx` | Sorts layers by `zIndex`, wraps each in a `<Sequence>` from `startMs`/`endMs`. |
| `src/layers/VideoRegion.tsx` | Video slot: geometry box, optional mask clip, fades, empty-slot placeholder. A stalled frame of a video is retried (`FRAME_RETRIES` = 2, `FRAME_TIMEOUT_MS` = 120 s) instead of failing the render. |
| `src/layers/TextLayer.tsx` | Text layer; its in/out animations come from `lib/textAnim.ts`. |
| `src/lib/textAnim.ts` | `textLook`: a text layer's in/out animation at a frame. Shared by the drawn text and a text matte so both move identically. |
| `src/lib/geometry.ts` | `boxAt` (keyframe interpolation + easing), `clipInset` (mask → CSS clip-path). |
| `src/lib/media.ts` | `mediaSrc`: asset uri → loadable source (URL or public-dir file). |
| `src/lib/scramble.ts` | Deterministic "scramble" text decode (hash based, no `Math.random`). |
| `src/lib/time.ts` | `msToFrame`, round half up. MUST match `engine/exporter/timecode.py`. |
| `src/lib/matte.ts` | Export overlay: `exportsAsClip` (MUST match `engine/exporter/timeline.py`), `holesAt` (visible box ∩ mask, with fade opacity), `transitionOpacity`. |
| `src/lib/shapes.ts` | Clip shape helpers for `blocks.ts`: star / circle from a centre, tile reveals (first tile at 0), and the deterministic `hash01`. |
| `src/lib/blocks.ts` | ADR 0003 blocks: `trackValue` (per-property keyframes, same easing as geometry), `clipAt` (clip shape at a progress; tiles show their first tile at 0), `blockLook` (tracks → transform/opacity/filter CSS, clip path, seeded slices). `NEUTRAL` MUST match `presets.py`. Tracks are read 1 ms late (`FRAME_MS_SLACK`): stored times are frame starts rounded half up (frame 2 at 30 fps = 67 ms) while frames are exact (66.67 ms), so without it a hold ending on a frame covered that frame too. Pure. |
| `src/layers/Blocks.tsx` | Wraps any layer's content in its block look (+ `blend` as mix-blend-mode); used by text (frame-sized box) and shape layers. VideoRegion merges the same look into its inner box. |
| `src/layers/ShapeLayer.tsx` | `shape` layers: solid, gradient or grid lines inside an optional box. |
| `src/lib/mattes.ts` | Mattes (ADR 0003): a text or shape layer drawn as an inline SVG data image (pure, no network) used as the target's CSS mask (alpha; `inverse` cuts the source out), redrawn every frame at the source's own time: text animations, shape geometry keyframes, transform/opacity tracks. `maskStyle` lines the frame-sized mask up with the element's box. A layer used as a matte is not drawn itself. A text source is the drawn text's own CSS (`textCss`) in a `foreignObject`, with its family's bundled faces embedded (`fontFaceCss`): an SVG image sees no document fonts. `inverse` is an alpha filter, because Chrome paints no `foreignObject` inside an SVG `<mask>`. A video source, or one with other blocks (filter tracks, clip, slices, blend, `sourceTurn`), is declared unsupported (`drawableMatte`). |
| `src/lib/matteFrames.ts` | ADR 0009 cut-outs whose asset is `matteFrames` (a folder of grey PNGs): `matteFrameName` (`000000.png`, MUST match `engine/footage matte.frame_name` and the phone's `RenderPlan.kt`), `matteFrameAt` (the asset's frame → nearest matte frame, held at both ends), `matteColour` (the `derivedFrom` clip and its offset in whole frames), `matteFrameStyle` (CSS luminance mask stretched over the picture). Pure, unit tested in `matteFrames.test.ts`. |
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
  `style.scaleY` stretches the letters about it (CSS `scale(s, s x scaleY)`; text mattes use the same
  CSS).
- Text `style.outlineRel` (2026-12-26): `textCss` switches the fill off (`-webkit-text-fill-color:
  transparent`, its own property because a text matte sets `color`) and strokes the letters
  (`-webkit-text-stroke`, outlineRel x output height px, the text's colour). The stroke is part of
  the text, so `scaleY` and animation scales stretch it with the letters. v22's title outline on a
  render: lines 1-2 px of 718 wide, as the reference's.
- Effects are colour only (schema 1.1): `color_grade` as `{look: "cinematic", strength: 0..1}`
  (a subtle CSS filter set by the editor's `set_color_strength`) or as an auto look from the
  footage grader (`autoLookParams`: tone tables + saturation + skin protection, drawn by the
  inline SVG `LookFilter` in `VideoRegion.tsx`; its skin mask `SKIN_RAMPS` MUST match
  `engine/footage/look.py`; checked on a real frame, ~1/255), any other params are
  unsupported; and `color_correct` (the footage grader's per-clip correction: an inline SVG
  `feComponentTransfer` filter in `VideoRegion.tsx`, sRGB, referenced as `url(#cc-<layerId>)`;
  checked against the maths on a real frame, mean error about 1/255). Colour comes first, then
  the block filters (so a white silhouette after a look stays white). Text `style.italic`.
- **Blocks and presets (ADR 0003) — how every new edit is added.** The renderer draws blocks
  only (tracks, clip, slices, blend, shape layers); presets are expanded into tracks in Python
  (`copycut_schema.presets.expand_presets`) before the JSON gets here. A new edit is a preset
  file, never new code here. Mattes from text and shape layers are drawn (checked on real
  footage: image-filled text, its inverse, a shape window), animating ones too (a scale_in +
  rotate text matte, rendered: white through the matte vs the drawn text SSIM 0.9985 mid-animation).
  Not drawn yet (declared as unsupported): a matte from a video, a matte source with filter /
  clip / slice / blend blocks, and `path` clips. Checked on real footage with every registry preset and an
  inline preset from the project itself (a spin-in), unit tested in `lib/blocks.test.ts`.
  A clip with any block is baked into the export overlay (`exportsAsClip`).
- **Corner pin on text** (`pin`, 2026-12-26): `lib/blocks.ts` `pinCorners` (corners at a time,
  read 1 ms late as tracks are), `pinMap` (the projective map taking the pin's rect onto them)
  and `pinTransform` (that map as a CSS `matrix3d` in output px, origin 0 0); `Blocks.tsx`
  wraps the text in it INSIDE the transform / clip / filter boxes, so those act on the pinned
  picture. Unit tested (corners land, identity, key interpolation). v23's road lettering, the
  reference's own word through its pin: ink overlap 0.75-0.78 on five frames, the same as the
  fit that found the corners (the rest is the face). A pinned text is not a matte source.
- Assets with `alpha: true` (cut-out elements, e.g. VP9 WebM with alpha) render transparent.
- An alpha asset with `matteFrames` (ADR 0009) is a matte only: `VideoRegion.tsx` plays the
  ORIGINAL clip (`derivedFrom`, from frame msToFrame(offsetMs) + msToFrame(inMs), so matte frame
  and picture are the same source frame) inside `MatteFrame`, a box that is exactly the clip's
  whole picture (`placeCropped`; the clip asset needs `width` / `height`, else `asset:matteFrames`
  is reported unsupported) masked by that frame's PNG (`mask-mode: luminance`). Crop, turn, time
  map (a held matte keeps its frame), blocks and colour then apply as to any clip. The PNG is
  loaded and decoded under `delayRender` before the frame is taken (a CSS image is not waited for
  otherwise); it is a file in the public dir, so the renderer stays offline and pure.
- Fonts: `src/lib/fonts.ts` bundles League Gothic (SIL OFL, `src/fonts/` with its licence),
  loaded with the browser's `FontFace` from the render bundle (offline, `delayRender` until ready).
  Font files are inlined as data URLs (`?inline` imports, `remotion.config.ts`) so a text matte can
  carry the same bytes.
  Its narrow widths are families of their own, because the schema has no width field: "League
  Gothic Condensed" (75%) and "League Gothic Semi Condensed" (87.5%), checked on renders (ink
  width/height 2.30 and 2.91). Any other family renders only if installed on the render machine,
  else Noto Sans / sans-serif. Also bundled (approved 2026-11-26): "Noto Serif Display Condensed",
  one static 62.5%-width SemiBold face subset to Latin-1 (43 KB), registered for weights 100-900
  so no faux bold; v6's lyric titles use it (fitted to the reference's ink width, see
  `templates/authoring/text_fits.py`). Metric-compatible open stand-ins are bundled UNDER the Mac names
  templates use (as Linux font configs alias them): Arimo as "Arial", Gelasio as "Georgia", Tinos
  as "Times New Roman", Cousine as "Courier New" (OFL, Latin + punctuation + currency incl. ₹,
  46-73 KB each); same advance widths, so titles set identically off a Mac (v9/v13/v16
  reconstructions within 0.0002 of the Mac fonts). Look-alikes, also under the Mac names and scaled with `sizeAdjust` to
  the Mac face's ink height: Anton = Impact, Archivo Black = Arial Black, Archivo Narrow = Arial
  Narrow, Pinyon Script = Snell Roundhand, Comic Neue Bold = Chalkboard SE (key reconstructions
  v11/v15/v16/v18/v30/v31/v32 within 0.0004 of the Mac fonts, v8 -0.0009). Also Cabin =
  Gill Sans (Himachal's title refitted to it: 0.9929 vs 0.994 with the Mac face), PT Sans =
  Trebuchet MS, Kalam Bold = Marker Felt, Mulish = Avenir Next. Orbitron (2026-12-26, under its own name, the
  whole variable file) for v23's square shouted caption, and Oxanium (same day, same terms) for v23's
  lettering on the road: of six open square faces drawn through the fitted pin it and Rajdhani
  Bold overlapped the reference's ink best (0.773 / 0.777; Orbitron 0.718). Every family a template names is
  bundled; `fonts.test.ts` fails if a template names one that is not. Noto for Indic scripts is not bundled yet (TODO in `TextLayer.tsx`).
  The Android renderer uses these same files (Gradle packs `src/fonts` as app assets) through its
  own copy of this table, `apps/android/.../render/Text.kt BUNDLED_FONTS`: its unit test reads
  `fonts.ts` and fails when the two differ, so change both together (keep one entry per line in
  the `{ family, src, descriptors }` shape the test parses).
- Text is drawn WITHOUT macOS font smoothing (`FONT_SMOOTHING` = `antialiased` in `lib/textAnim.ts`,
  set on the drawn text and inside the SVG of a text matte, so both stay identical): Chrome on a
  Mac otherwise thickens glyphs (5-7% more ink, ~25% on hairline scripts), which phones and Linux
  render workers do not. Reconstructions after it (2026-11-29): no key down by more than 0.0001,
  text-heavy ones up to +0.0011, Himachal 0.9929 unchanged; no title needed a refit
  (`studio/eval/THRESHOLDS.md`).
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
