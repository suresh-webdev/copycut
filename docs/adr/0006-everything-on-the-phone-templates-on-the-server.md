# ADR 0006 — Everything on the phone; only templates on the server

**Status:** accepted · 2026-11-19 (direction set by the product owner: "templates JSON only by
server; video upload to template to grading, all only on mobile")

## Context
ADR 0005 keeps media on the phone but sends proxies and pieces to a server for the heavy work
(analysis, matching, cut-outs, render). That still costs server GPU time per user and moves
user video off the phone, even briefly. The product owner wants per-user server cost near zero
and the user's videos never to leave the phone, without losing quality.

What the AI is used for is narrow (measured in this repo): how a frame looks (SigLIP 2 image
vectors), a few words about what is in it (opening/closing roles, subject kind), where the
subject is (boxes), and cutting the subject out (SAM 2.1). Florence-2's free-form captions are
only searched for a handful of words, and it is the slowest step (~4 min per minute of 4K
footage on an M-series Mac).

## Decision

### 1. The split
- **Server**: the template catalogue (template JSON + its reference vectors), sign-in (Firebase,
  ADR 0005) and, later, payments. Templates are made centrally by the analyzer (unchanged),
  never per user.
- **Phone**: everything from the user's videos to the finished Reel — analysis (profiles),
  matching, cut-outs, grading, preview, final render and editor-export packaging. No user
  video, proxy, profile or piece is uploaded. ADR 0005's analysis / match / render jobs become
  unnecessary for users (kept only as development tools until the phone path passes its gates).

### 2. Only the parts of the models we use ("model diet")
| Need | Today | On the phone |
|---|---|---|
| How a frame looks (variety, similarity to the reference) | SigLIP 2 base, image + text towers | SigLIP 2 **image tower only**, int8 (~90 MB) |
| Roles and subject words ("sunset", "road", "beach", "person") | Florence-2 captions searched for words | the same SigLIP image vector against a **fixed word list embedded once on the server** (zero-shot), shipped as a small vector file |
| Where the subject is (cut-out aim, crop, doubled-person rule) | Florence-2 object detection | **MediaPipe Object Detector** (EfficientDet-Lite, Apache-2.0, ~5 MB) |
| Cut the subject out | SAM 2.1 small | **EdgeTAM** (Meta's on-device SAM 2, Apache-2.0) or SAM 2.1 tiny, quantised |
| Quality, motion, colour sums, shots | ffmpeg filters | Media3 / MediaCodec decode + small GPU/CPU measures (same numbers) |

Florence-2 leaves the user path. Total model download ~150 MB (fetched on first launch, not in
the Play Store package), licences Apache-2.0 / MIT (commercial use allowed). Runtime:
LiteRT or ExecuTorch with the phone's GPU/NPU where available.

### 3. Matching and grading in Kotlin
`services/footage` logic (needs-first scoring, variety, roles, crop, cut-out checks, beam
search, grading maths) is pure and is ported to Kotlin. The Python version stays the reference:
both run the same test fixtures and must give the same picks and the same numbers.

### 4. An on-phone renderer
Remotion runs in Chrome and cannot run on a phone. A Media3 Transformer + GPU shader renderer
draws the same project JSON: layers, geometry/masks, blocks and presets (ADR 0003), text,
cut-outs (alpha), colour correction and looks, music. The JSON contract and schema do not
change. This also removes the Remotion company-licence question for a monetised app.

## Quality first
Quality is priority #1 (product owner). There is no reduced or no-AI tier: a model part is
only removed or replaced when the gates below show the result is unchanged, and a phone that
cannot run the full version is told so rather than given a weaker Reel.

## Quality gates (nothing switches to the phone path before it passes)
Measured on the trip footage set and the five reference Reels, against today's full models:
1. **Looks**: int8 image-tower vectors vs today's: cosine ≥ 0.98 per frame; same variety picks.
2. **Roles and subjects**: zero-shot word decisions agree with today's Florence-caption
   decisions on ≥ 90% of described frames; disagreements reviewed by eye.
3. **Boxes**: person boxes IoU ≥ 0.8 vs today's on the frames both detect; recall of people ≥ 95%.
4. **Cut-outs**: mask IoU ≥ 0.95 vs SAM 2.1 small on the same prompts, and they pass `matte_ok`.
5. **Matching**: same outcome counts (good / usable / empty) ± 2 slots and ≥ 90% identical picks.
6. **Render**: the phone renderer rebuilds the five reference Reels with SSIM within 0.005 of
   Remotion (today 0.958-0.992), and Himachal within 0.005 of 0.994.
7. **Speed** (target, mid-range phone, 6 GB RAM): a 1-minute clip analysed in ≤ 60 s in the
   background; a 22 s Reel rendered in ≤ 2 min.

## Consequences
- Per-user server cost ~0; user video never leaves the phone (privacy at its simplest; the
  Play Store data-safety answer becomes "no media collected").
- Minimum device: ~6 GB RAM, Android 10+; older phones are slower, never wrong.
- Work, in order: (1) the model-diet experiment on stored trip profiles (cheap, decides early
  whether quality holds); (2) models exported and quantised, measured against gates 1-4;
  (3) Kotlin port of matching/grading against shared fixtures (gate 5); (4) the phone renderer
  (gate 6, the largest piece); (5) switch the app to the phone path and retire the user-facing
  server jobs of ADR 0005.
- Users cannot yet turn their own reference Reels into templates on the phone; templates stay
  central (a later decision).
- New dependencies (LiteRT or ExecuTorch, MediaPipe Tasks, EdgeTAM weights) each need approval
  in `guardrails.toml` when their step starts.

## Results

**Owner, 2026-12-25:** the phone path is the product: videos recreated in the template accurately
enough that the user cannot tell theirs from the template's, with no request to the cloud;
packages may be installed as needed (each still gets its licence check and `guardrails.toml`
entry). The server-matte alternative for cut-outs is therefore off the table.

**Gate 1, looks (2026-12-25, measured on this Mac, not on a phone).** The SigLIP 2 image tower
exported alone to ONNX (`torch.onnx.export`, opset 17, input 1x3x224x224 as the processor
prepares it, output the pooled 768 vector) and run with ONNX Runtime on the CPU, against today's
torch vectors on 122 frames (7 coast/temple clips and the Japan gallery, one frame every 3 s):

| Version | Size | Cosine vs today (mean / min) | Largest change in any frame-to-frame likeness |
|---|---|---|---|
| float32 | 354 MB | 1.0000 / 1.0000 | 0.0000 |
| float16 | 177 MB | 1.0000 / 1.0000 | 0.0010 |
| int8, dynamic, all layers | 94 MB | 0.7345 / 0.5625 | 0.3225 |
| int8, MatMul only, per channel | 97 MB | 0.7701 / 0.6237 | 0.3217 |
| int8, only the MLP layers | 177 MB | 0.7722 / 0.6246 | 0.3206 |

Float16 passes the gate (≥ 0.98 per frame); every dynamic int8 version fails it, so the "int8,
~90 MB" line of the table above becomes **float16, 177 MB** unless a calibrated (static)
quantisation is shown to pass. Not measured yet: the same model on Android (ONNX Runtime Mobile,
MIT, proposed as the one runtime for this model and the cut-out model), its speed there, and
whether the phone's frame preparation (decode, resize to 224x224) gives the same vectors.

**Gate 1 on Android (2026-12-25, emulator: API 36, arm64, one core, 2 GB; not a real phone).**
`apps/android .../analysis/Looks.kt` runs the file written by `copycut_analyzer.phone_looks
export` with ONNX Runtime 1.32 (CPU). 31 model-ready frames from ten real clips, against the
desktop's vectors for the same frames:

| File | Size | Cosine (mean / min) | Largest change in any frame-to-frame likeness |
|---|---|---|---|
| float16 weights, float16 sums (arm64 runs them natively) | 177 MB | 0.9987 / 0.9935 | 0.0150 |
| float32 | 354 MB | 1.0000 / 1.0000 | not measured |
| float16 weights cast to float32 on load (the one kept) | 177 MB | 1.0000 / 1.0000 | 0.0005 |

All three pass; the third is exact at the small size, so it is the phone's looks model. ONNX
Runtime (MIT) is the phone's model runtime: it ran the model unchanged, where LiteRT and
ExecuTorch each need their own conversion. Time on the emulator was 0.4-1.0 s a frame on its
single core, which does not predict a phone. Still open for this gate: frames prepared on the
phone (decode, resize) instead of handed over ready, speed and memory on a real phone, and how
the 177 MB file reaches the phone.

**Gate 1 with the phone's own frame preparation (2026-12-26, emulator).** `analysis/FrameReader`
and `LookFrames.kt` decode a clip, pick each second's frame, shrink it, turn the stored values
into colour, stand it upright, tile and resize it, and run the model: everything a profile's
`embeddings` need. Five clips (1080p at 25 and 50 fps, 4K, one stored sideways with a rotation
flag, one 4:3 at 29.97 fps; 44 samples), against the same clips through the desktop profile code
(`apps/android/tools/looks_clip.py check`):

| Desktop frames made with | Shrunk frames differ by | Cosine (worst clip: mean / min) |
|---|---|---|
| ffmpeg's default colour path (what profiles and reference vectors use on 2026-12-26) | 1.7-2.9 levels | 0.9813 / 0.9731 |
| swscale's exact path (`flags=area+accurate_rnd+full_chroma_int`) | 0.06-0.32 levels | 0.9996 / 0.9993 |

Sample counts agree on every clip. The phone's frames equal an exact calculation from the
decoded values to 0.0 levels, so the difference in the first row is the DESKTOP's: ffmpeg's
default conversion to RGB comes out about 2 levels dark on every channel and shares one colour
sample between two pixels. Two of the five clips miss the 0.98 gate against it. Two more
findings: (1) decoding to a GL texture, as the renderer does, cannot be used for analysis: the
device does the colour conversion (emulator: 4.6 levels off, cosine 0.968 at worst); (2) the
desktop labels the frame from just under n + 0.5 s as second n (ffmpeg's `fps` filter); the
phone does the same so vectors line up.

**The desktop made exact (2026-12-26).** The matcher's looks frames (`features.EXACT_AREA`) and the
analyzer's reference frames (`signatures._EXACT_RGB`) now take the exact path, profiles are
version 6 (a version-5 profile keeps everything but its looks) and all 30 templates' reference
vectors were made again. `looks_clip.py check` against that code: ok on all five clips, worst
cosine 0.9993. A clip's vector moved by 0.1-0.5% on average (33 + 7 gallery clips; worst
sample 0.947). That small change re-picked most shots and moved gallery fits by up to 16
points either way (`docs/quality-checklist.md`, "Matching"): gate 1's 0.98 does not by
itself mean the phone will pick what the desktop picks. The analyzer eval's subject label
floor went from 0.6 to 0.58 (two zero-shot labels flipped; owner approved).

