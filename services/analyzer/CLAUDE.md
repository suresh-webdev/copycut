# services/analyzer — reference Reel → template JSON (the Reel processor)

Takes a Reel a user likes and produces a template that passes `validate_project`, with
`provenance.createdBy = "analyzer"` and warnings for what it could not detect.

    make analyze REEL=<file>     # → build/analyze/template.json  (about 10 s for a 22 s Reel)
    make eval                    # analyse the Himachal reference and score it against the key

## What it handles today

One style family: footage in a band on a plain dark background, hard cuts, regions that pop in
side by side, and text that appears at least once on the bare background. On the Himachal
benchmark it finds 76 of 76 cuts with zero false fades, the six strips with their closing mask,
the re-opening mask, all four texts (content, position, size, own start/end, scramble), the
key's font (Gill Sans, nearest of the installed candidates), beats within a median 29 ms of
the key (42 of 42, no extra), 9 of the key's 11 clip `startBeat`s and the same 64 masked clips.
Its template rebuilds the reference at SSIM 0.9954 (hand key: 0.994), measured with
`python -m copycut_eval.reconstruction --template build/analyze/template.json --out <dir>`.

**Those numbers come from one Reel that the settings were tuned on.** They do not show the
analyzer generalises. Treat any other Reel as unproven until a hand-made key exists for it.

## Files

| Path | Role |
|---|---|
| `analyzer_config.toml` + `config.py` | Every threshold, with comments. |
| `ingest.py` | Gate (ffprobe + limits) and proxy/audio ffmpeg commands. |
| `profiles.py` | ffmpeg reduces each frame to 1-pixel strips ("profiles"): row occupancy, changed rows/columns (any colour channel), edge columns, mean colour, masked means. No Python image library. |
| `layout.py` | Band per frame, episodes, dark-footage fix, keyframe simplification. |
| `cuts.py` | Full cuts (spike rule), region pops (rectangle of changed columns), boundary snapping. |
| `text.py` | Glyph groups on a text-only frame, style from pixels, OCR with the Tesseract binary. |
| `fonts.py` | Nearest font: renders each configured candidate with Tesseract's `text2image`, fits size and tracking, compares ink coverage. |
| `transitions.py` | Fade / dip-to-black vs hard cut at each boundary, fitted on small luma grids. |
| `audio.py` | Band-split log-spectral flux onset curve, tempo, dynamic-programming beat tracker. |
| `build.py` | Measured pieces → template JSON (pure). |
| `run.py` | The pipeline and CLI. |

## How the key ideas work

- **Measure inside the band only**, so the band opening or closing is not mistaken for a cut.
- **A cut is a spike**: a large share of the band changes, far more than on the frame before.
  Fast motion stays high for several frames and so does not spike.
- **A region pop** is a contiguous run of columns that changed over the full band height while
  the rest stayed still; its sides are snapped to columns that carry an edge on most rows.
- **Dark footage shrinks the measured band** for exactly one clip. Because that error is
  one-sided and aligned to the clip's cuts, it is replaced by the neighbours' trend.
- **The band animating over still footage is a `mask`**, never a `geometry` resize. This is
  assumed, not measured, for this family. Dark footage covering only part of a clip (a run of
  frames ending or starting on a cut) is undone the same way as a whole dark clip.
- **Beats**: ffmpeg splits the audio into octave bands; the onset curve is the mean rise of log
  band energy; beats are chosen globally by dynamic programming (Ellis 2007). The old greedy
  follower anchored on the strongest early onset and could not follow the phase shifts between
  sections, which put it ~0.3 s off the key in the intro and the features section.
  A track that starts out of digital silence (a song excerpt) jumps to full level: that rise is
  the edit point, not a hit, so its two steps carry no onset. It used to add a beat at 110 ms
  and pull the intro beats 64-145 ms off; without it they are 6-40 ms off the key.
- **`startBeat`** is set when a beat falls up to 4 frames after a clip's cut or 1 before it.
  Cuts closer than half a beat to a neighbouring boundary are subdivisions (the 16th-note
  montage, the intro strips popping ~3 per beat) and get none; the key does give two strips one.
- **A few dark rows at the footage's edge** (feat_02: 3 px): where the band edge is in the same
  place (±2 px) on both sides of a clip the layout is not moving, so any shrink over 1 px in
  that clip is footage. The end of the band opening (mont_58, 3.5 px) keeps its mask because
  the edge moves across it.
- **Text colour** is the median of the glyph core, not its mean (edge pixels pulled it to #FCFCFC).
- **Each text is followed on its own** (glyph mask brightness vs the ring around it); frames
  where the footage is as bright as the glyphs give no evidence and are skipped. A steady
  brightness ramp is a `fade` in/out, changing glyphs without a ramp are a `scramble`.
- **Fonts**: small text (under `font_min_height_px`) cannot separate families and takes the
  Reel-wide best family (area-weighted). Size comes from the matched font's own ink height,
  and `position` is the centre of the renderer's layout box (ink centre moved by the font's
  side bearings and ascent/descent, measured from an "H"-bracketed render).
- **Soft transitions** are fitted only between the neighbouring boundaries, on grid cells that
  show footage the whole time; the longest window that fits wins, and it is reported only when
  its residual is ≤ 25% of the hard-cut residual. On the benchmark the nearest rejected
  candidate sits at 80%.

## Not detected (each is stated in the template's warnings)

- Cut-outs (a subject layered over another clip). They stay inside the clips.
- Wipes, zooms and other soft transitions besides fades and dips: reported as hard cuts.
  Dissolves the cut detector itself misses are not looked for (only detected boundaries are
  fitted).
- What a shot shows (`shotType`, `subject`) and camera direction. `colorMood` and
  static/handheld come from averages and are rough.
- The exact font: only the nearest installed candidate (`FONT_APPROXIMATED` per text layer).
  Candidates are macOS family names; `text2image` is part of the Tesseract install on macOS,
  but Linux workers need Tesseract's training tools and their own `font_dir`/list. Without it
  the default family is reported.
- Text that never appears on the bare background.
- `endBeat` on clips (the key sets none either).
- Small-text letter spacing is fitted per word from its ink width; at 13 px a pixel of width is
  ~0.01-0.02 em, so it differs from the key's hand-tuned values by that much (0.015/0/0.054 vs
  0.03/0.02/0.03). The coverage-weighted ink height of those words is 13.0 px, so their size
  (0.0145) is kept rather than the key's 0.014.
- Reels outside the family: full-frame edits, moving/scaled layouts, non-dark backgrounds.
- Beat phase where the music has equally strong hits on every 16th note is ambiguous from
  energy alone (one 7-beat stretch on the benchmark is ~80 ms off the key). The key's own
  beats (librosa) lag the onsets we measure by a constant ~30-40 ms; it is not offset away.
  The tempo (121.5 BPM, autocorrelation) differs from the key's 123.05, but the key's own beats
  give 121.6 over 4- and 8-beat spans: 123.05 is its single-interval median, quantised to the
  librosa hop.

Next steps need models (all free and open source, to be approved in `guardrails.toml`): an
image-embedding model for `refFrames` and shot labels, a segmentation model for cut-outs.

## Rules

- Runs in sandboxed, network-isolated workers; no network imports.
- Frame sampling is for analysis only — never assemble a shot from frames of different videos.
- Unsupported or undetected things go into `warnings`; never guess a transition.
- Every stage has a metric in `eval/`; `make eval` must pass before a change lands.
- Messages and logs carry counts and ids only, never file names or text content.
