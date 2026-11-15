# services/exporter — project JSON → editor package

Target package (root CLAUDE.md §5.6): timeline via OpenTimelineIO (FCPXML for Resolve/Final
Cut, FCP7 XML for Premiere, OTIO), transparent ProRes 4444 overlays for graphics that do not
transfer, a text-content file, `media/` with originals on relative paths, master JSON and a
reference MP4. DaVinci Resolve first.

## Status

Only `src/aurashot_exporter/timecode.py` exists: `ms_to_frame`, `frame_to_ms`, `exact_rate`
(29.97/59.94/23.976 as exact rationals), round half up.

## Rules

- `ms_to_frame` MUST stay identical to `services/renderer/src/lib/time.ts`; the two share test
  vectors. Change both together or renders and exported timelines cut on different frames.
- Real cuts with real in/out points — one clip per slot, straight from `slot.source`.
- What an NLE cannot represent natively is pre-rendered as an overlay, not dropped. For the
  Himachal template that means: the animated band `mask`, the scramble title, and the strips.
- Every export is verified by importing into Resolve; fixtures and expected clip lists go in
  `eval/export/`. Clip count and timing must be identical.
- No network imports; runs in isolated workers.
