# packages/media — gate for untrusted media

Every uploaded file is untrusted (root CLAUDE.md §10). This package probes a file with ffprobe
and enforces limits BEFORE anything decodes or transcodes it.

## Files

| Path | Role |
|---|---|
| `src/copycut_media/probe.py` | `probe(path, limits)` → `ProbeResult`; raises `MediaRejected(code, message)`. `interpret()` is the pure part (ffprobe JSON → result) and is what tests exercise. |
| `src/copycut_media/final_render.py` | Final MP4 worker: stages local assets, probes actual transfer metadata, tone-maps HLG/PQ to BT.709, checks the canvas is at delivery size, then calls the installed Remotion binary at H.264 CRF 16, one frame at a time (`--concurrency=1`: rendered side by side, the first frame of a shot from a fragmented MP4 was sometimes the key frame after it, differently on each run; 18 frame-numbered cases all right and equal on two runs with it, travel_v10 54 s instead of 47 s, travel_v23 158 s instead of 106 s; the preview keeps 3 at a time for speed and can show that frame), with a 120 s per-frame wait (`FRAME_TIMEOUT_MS`: a 4K HEVC original can exceed Remotion's 28 s default) and one retry of the whole render (`RENDER_ATTEMPTS`: the render is a pure function of the project; a second failure is raised). `render(..., overlay=True)` renders the editor-export overlay instead (ProRes 4444 + alpha, `yuva444p`). `media_path` is the shared guard against URIs escaping the media folder. |
| `src/copycut_media/render_job.py` | `python -m copycut_media.render_job --project P --bundle ZIP --out OUT --renderer DIR` (ADR 0005): render from the pieces the phone uploaded — per used clip ONE continuous piece of the original + `manifest.json` (`assetId`, `startMs` in the original, `file`). Untrusted: only `manifest.json` and `clip_NN.(mp4\|mov\|m4v)` names, each entry's size checked against the limits BEFORE extracting (zip bombs), every piece probed. `rebase` (pure) shifts every slot and derived cut-out onto its piece and refuses a moment the piece does not cover. |
| `src/copycut_media/limits.py` | `MediaLimits.load()` reads the TOML below. |
| `src/copycut_media/media_limits.toml` | Size, duration, dimension limits and codec/container allow-lists, each with its reason. |
| `tests/test_probe.py`, `tests/test_final_render.py` | Probe fixtures plus final-render staging, HDR detection and frame-rounding tests. |

## Rules

- Only `MediaRejected.code` is safe to log; messages and paths are not. Callers log asset ids.
- Limits live in the TOML, never at call sites. Loosening one needs a recorded reason.
- Size is checked before ffprobe even opens the file.
- Width/height are reported upright: phones store portrait video as landscape + a rotation flag
  (display matrix or legacy `rotate` tag), and every consumer (crop, fit, upscale) needs the
  size the viewer sees.
- HDR detection: `arib-std-b67` → `hlg`, `smpte2084` → `pq`; renders must tone-map these first.
- Tone-map = BT.2408 display-light method from filters every FFmpeg has (no zscale):
  16-bit RGB → `lutrgb` to linear → `colorchannelmixer` BT.2020→709 → `lutrgb` roll-off + gamma
  2.4. `lutrgb` is integer-only — feeding it float silently garbles the picture. HDR white
  (203 nits) lands at ~96% SDR. `test_tone_map_hits_reference_levels` runs real FFmpeg; never
  mock it away.
- Runs only inside sandboxed, network-isolated workers. No network imports here.
- Final rendering accepts relative media URIs only and prints counts, never paths or filenames.
- Final canvas dimensions come from project `meta` (the reference's ratio, short side 1080);
  the renderer never overrides them.
- ffprobe calls use an argv list with a timeout; never build shell strings.

## Branded match exports

The uploaded-pieces worker adds a small “Made with CopyCut” watermark on a
contrasting plate, above the edit for the duration of the final MP4. The layers
are added after rebasing, to the delivery copy only. Stored projects, desktop
editor previews, editor-overlay exports and the generic render path are unchanged.
This is launch branding, not a premium entitlement, posting workflow, or a
change to media handling. The worker was exercised locally with a two-shot
portrait project: all 30 frames contain the mark and the unmarked region matches
the control within normal encoding variation. Android gallery-to-export still
needs an end-to-end check on a real device.

The matched export worker stages only assets referenced by the edit, plus its
soundtrack and any ancestor needed by a derived asset. The phone sends only
picked footage pieces, although the matched project retains unpicked gallery
options. An unpicked clip without an uploaded file must not break the export.
An actual missing timeline input is still a failure; no effect is dropped to
make the export pass.

### Pre-generated subject masks

For a validated project that already has a matte-frame asset, the final renderer
stages its declared sequence of grayscale PNGs individually. It checks paths,
format and consistent dimensions rather than treating the matte directory as a
single video file. The Android upload allowlist is unchanged; this does not
generate a matte archive or let a phone upload one.

Local verification used the previously approved portrait musician cutout with a
generated 13-frame matte and two replacement clips. The 58-frame delivery output
and the output rendered after rebasing on an uploaded clip piece (after preparing
the same trusted mask locally) had identical decoded full-size frame hashes.
The mask changed the rise frames, without full-frame blackouts or a shift after
the pre-cut rise. This checks the shared delivery renderer and rebase path only;
Android matching and export do not yet generate the masks.

## Local preview replay

For a validated project with already-staged media (including small preview
sources, if prepared separately), run:

```sh
python -m copycut_media.final_render --preview --project P --media DIR \
  --out PREVIEW.mp4 --renderer engine/renderer
```

The explicit preview flag uses the same project, media staging, HDR handling,
and compositor, with half-size H.264 settings. Output dimensions are rounded
to even pixels by Remotion. It does not resize input clips or create a
cache, add export branding, start an API job, or change the normal delivery
or transparent overlay modes. Use a separate local output file.

The bundle worker also supports a local opt-in replay:
`python -m copycut_media.render_job --preview --project P --bundle ZIP --out PREVIEW.mp4 --renderer DIR`.
It uses the existing checked extraction and piece rebasing, records the
probed upright dimensions of preview pieces, and renders without adding the
delivery watermark. There are no new accepted input file types, API flags,
or persistent files. The bundle replay does not generate missing cut-outs
or supply a missing soundtrack; any needed media must already be supported
by the job's existing data flow. Normal worker invocations remain branded
full-size delivery.
