# engine/exporter — project JSON → editor package

Target package (root CLAUDE.md §5.6): timeline via OpenTimelineIO (FCPXML for Resolve/Final
Cut, FCP7 XML for Premiere, OTIO), transparent ProRes 4444 overlays for graphics that do not
transfer, a text-content file, `media/` with originals on relative paths, master JSON and a
reference MP4. DaVinci Resolve first.

## Status

`make export PROJECT=<json> MEDIA=<dir> [OUT=<zip>]` builds the package. Built and tested on a
matched Himachal project; **not yet imported into Resolve or Premiere** (human step: record
the result in `studio/eval/export/` and `studio/eval/THRESHOLDS.md`).

| Path | Role |
|---|---|
| `timecode.py` | `ms_to_frame`, `frame_to_ms`, `exact_rate` (29.97/59.94/23.976 exact), round half up. |
| `timeline.py` | `build_timeline`: project → OTIO. One clip per clip-exported slot (`exports_as_clip`), static `framing` in clip metadata, lanes packed per `zIndex`, overlay clip on top carrying beat (blue) and section (yellow) markers, music on A1. `write_timelines` writes `.fcpxml`, FCP7 `.xml`, `.otio` and sets the frame size the adapters get wrong. |
| `package.py` | `build_package`: validates, writes timelines, renders `reference.mp4` and `overlays/overlay.mov` via `copycut_media.final_render.render`, copies the originals the timeline uses into `media/`, writes `text.txt` and `project.json`, zips (media stored, not re-deflated). Prints counts only. |

Package layout: `timeline.fcpxml`, `timeline.xml`, `timeline.otio`, `overlays/overlay.mov`,
`media/<asset uri>`, `text.txt`, `project.json`, `reference.mp4`.

### How graphics transfer

Everything an editor cannot rebuild (background, strip masks, fades, text animation,
cut-outs, effects) lives in ONE transparent overlay: the background is drawn as a matte with
holes exactly where clip-exported footage is visible (`engine/renderer/src/lib/matte.ts`).
Fades and masks become hole opacity/shape, so the timeline needs only plain cuts.
Colour-corrected and graded clips (`color_correct`, `color_grade`) stay real clips but go to the editor UNGRADED; `text.txt`
lists each one's look and strength, and `reference.mp4` shows it.

A clip with any block (ADR 0003) other than an opacity track is not clip-exported: an editor
timeline has cuts and dissolves only, so zooms, wipes, reveals, glitches and filters are baked
into the overlay. A fade (an opacity track only) stays a real clip; the overlay hole follows it.

### Known limits

- **Clip framing** (FCPXML only): each clip gets `adjust-crop` (trim), `adjust-conform fit` and
  `adjust-transform` (position/scale) computed by `framing()` from the region box, `fit` and
  `source.crop`, so the clip sits exactly where the renderer draws it. A test applies the
  editor's model (fit → trim → scale → move) and checks it against the renderer's placement.
  Units follow the FCPXML reference (% of frame height, y up); **unverified until the first
  Resolve import**. Regions whose box moves are baked into the overlay instead
  (`exports_as_clip`). The Premiere XML has no framing yet: add Basic Motion/Crop only after
  the FCPXML units are confirmed in Resolve.
- Media paths are relative (`media/...`); Resolve/Premiere ask to relink on import: point
  them at the unzipped folder.
- The FCPXML adapter names each `<asset>` after the first clip that uses it (cosmetic).
- The adapter's FCPXML *reader* truncates float seconds, so frame exactness is tested by
  parsing the XML directly (`tests/test_timeline.py`).

## Rules

- `ms_to_frame` MUST stay identical to `engine/renderer/src/lib/time.ts`; the two share test
  vectors. Change both together or renders and exported timelines cut on different frames.
- Real cuts with real in/out points — one clip per slot, straight from `slot.source`. The
  in-point is `ms_to_frame(inMs, project fps)`, exactly how the renderer trims.
- What an NLE cannot represent natively is pre-rendered as an overlay, not dropped. For the
  Himachal template that means: the animated band `mask`, the scramble title, and the strips.
- Every export is verified by importing into Resolve; fixtures and expected clip lists go in
  `studio/eval/export/`. Clip count and timing must be identical.
- No network imports; runs in isolated workers.
