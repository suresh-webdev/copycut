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
