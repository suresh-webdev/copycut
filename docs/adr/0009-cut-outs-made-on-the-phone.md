# ADR 0009 — Cut-outs made on the phone

**Status:** accepted · 2026-12-10. Proposed 2026-11-28 (asked for by the product owner:
"maintaining quality as well as handling it within the phone itself"); §3-5 (edge filter, matte
format, both renderers) approved 2026-11-28; the model choice (§2, §6) and the replacement of
gates 1-2 below (see "Proposed change to the gates" at the end) approved by the product owner
2026-12-10: EdgeTAM + connected-region cleanup, subject to the blind review in that change.
Refines ADR 0006 §2 ("Cut the subject out") and its gate 4.

## Context
A cut-out layer draws only the subject of its clip (schema `cutout`). Today the footage matcher
makes it on a computer: SAM 2.1 small (Apache-2.0) tracks a box prompt over the interval at
1024 px and `matte.write_alpha` encodes the original pixels plus the matte as a VP9 WebM with
alpha (`alpha: true` asset, `derivedFrom` the clip). Two things stop that on the phone:

1. SAM 2.1 small is too heavy for a phone (ADR 0006 already names EdgeTAM or SAM 2.1 tiny).
2. Android's hardware decoders drop VP9 alpha, so the phone renderer cannot read the asset it
   would produce. It draws every other template video layer (878 of 939); the 61 cut-outs are
   the rest.

## Decision

### 1. Made once, when footage is matched — never while rendering
The phone segments each cut-out interval right after matching (only intervals a cut-out slot
uses, typically 0.3-3 s each), checks it with the same `matte_ok` rules, and stores the matte.
Preview, final render and export then read stored mattes: deterministic, the same in every
render, and render speed does not depend on the model.

### 2. Model: EdgeTAM, chosen by measurement
EdgeTAM (Meta's on-device SAM 2 variant, Apache-2.0 code and weights, ~56 MB) is the first
choice; SAM 2.1 tiny (Apache-2.0, ~156 MB) is the fallback. Both take the same box prompt and
track with a memory of earlier frames, so the matte does not flicker the way per-frame
segmenters do. The pick is made by the comparison below against SAM 2.1 small; a model that
misses gate 4 is not used.

### 3. Sharp edges at full resolution
The model's mask is low resolution (256 px logits for a 1024 px input). It is upscaled once with
an edge-aware (guided) filter that uses the full-resolution frame as the guide, so the edge
follows the real outline instead of a soft or stair-stepped one. A GLES shader on the phone; the
same maths in Python for the reference path and its tests.

### 4. Stored as lossless greyscale frames beside the original
A matte is a folder of 8-bit greyscale PNGs, one per output frame of the interval, sized to the
clip scaled to the output's long side (1920). Lossless, because compression artefacts sit exactly
on the edge where they show. A 3 s cut-out is ~90 frames of ~20-60 KB. The colour comes from the
ORIGINAL clip (no re-encoded copy of the user's pixels), which also keeps the continuity rule
trivially true: the cut-out is that clip at that offset.

Schema (additive, optional, no version bump): an `alpha: true` asset may carry
`matteFrames: {count, fps}` instead of a playable alpha video: its `uri` is then the PNG folder,
its colour is `derivedFrom.assetId` from `derivedFrom.offsetMs`. `validate.py` requires
`derivedFrom` with it. Existing VP9-alpha assets stay valid (the studio and the computer path keep
writing them until the phone path passes its gates).

### 5. Both renderers draw it the same way
- Phone: the matte frame is one more texture multiplied into the clip's coverage — the path the
  text mattes already use (`Compositor`'s matte uniforms).
- Web (Remotion): the original video with the frame's PNG as a CSS luminance mask. Deterministic,
  no network, so the renderer stays pure.
Checked as every phone feature is: emulator render vs Remotion, SSIM Y per segment.

### 6. Runtime on the phone
LiteRT (Google, Apache-2.0) with the GPU delegate, or ExecuTorch (Meta, BSD) — chosen in the
on-device step by speed and memory on a real mid-range phone; ready exports of EdgeTAM exist for
both families, and each export's licence is checked before use. Weights are fetched on first use
of a cut-out template, pinned by sha256, not bundled in the Play package. The runtime and the
weights are new dependencies: each gets a `guardrails.toml` entry when its step starts.

### 7. Never a bad cut-out
If the matte fails `matte_ok`, or the model's own confidence is low, the cut-out is left out with
the existing `EDIT_ADAPTED` warning and a plain-language reason, exactly as today. A slow phone
waits longer at the "preparing" step; it never gets a lower-quality matte.

## Quality gates (ADR 0006 gate 4, made concrete)
On the trip footage set, same frames and box prompts, against SAM 2.1 small:
1. Mean mask IoU ≥ 0.95 on the cut-outs SAM 2.1 small's matte would be used for (`matte_ok`).
   Not reachable by SAM 2.1 small itself (see the results); replacement proposed there.
2. The same `matte_ok` decision on ≥ 90% of prompts.
3. Boundary F (2 px at 1024) and frame-to-frame flicker no worse than 0.02 below / above SAM's.
4. After the edge filter: the rendered cut-out frames within 0.005 SSIM of the VP9-alpha render.
5. Speed (mid-range phone, 6 GB): a 3 s cut-out prepared in ≤ 15 s; peak memory ≤ 1.5 GB.

## Order
1. Desktop comparison of the candidates (no new dependency: `transformers` already has both).
2. Matte format: schema field, writer in `engine/footage`, both renderers, emulator check (gate 4).
3. Model on the phone: export, runtime, real-device speed and memory (gate 5).
4. Switch the app's cut-outs to the phone path.

## Comparison results (step 1, 2026-11-28)
42 box prompts from the trip clips' stored subject boxes (people, boats, cars; 40 clips, 4K),
1.5 s around each prompt at 30 fps, segmented at 1024 px; `transformers` 5.23 on an M-series
GPU. Scores vs SAM 2.1 small; "accepted" = the 17 prompts whose SAM 2.1 small matte passes
`matte_ok` (the cut-outs that would be used).

| Compared with SAM 2.1 small (box) | ms/frame | IoU mean / median (accepted) | ≥ 0.95 | boundary F | flicker (SAM 0.098) | same `matte_ok` |
|---|---|---|---|---|---|---|
| EdgeTAM | 237 | 0.809 / 0.901 | 7/17 | 0.647 | 0.096 | 34/42 |
| EdgeTAM + keep-connected-regions cleanup (both sides cleaned) | 237 | 0.810 / 0.940 | 8/17 | 0.679 | 0.089 | 36/42 |
| SAM 2.1 tiny | (not timed alone) | 0.774 / 0.943 | 8/17 | 0.664 | 0.125 | 35/42 |
| **SAM 2.1 small itself, box + one torso point** | 1910 | 0.745 / 0.907 | 7/17 | 0.653 | 0.123 | 34/42 |

Findings:
- **Gate 4 as written cannot select a model.** SAM 2.1 small disagrees with itself as much when
  the prompt changes slightly (last row) as EdgeTAM disagrees with it. A box from the detector
  is ambiguous (person / person + bag / two people), and each model resolves it its own way;
  disagreements are already present on the prompt frame (IoU 0.82 there vs 0.78 twenty frames
  later), so they are not tracking drift.
- EdgeTAM is inside that noise floor, 5.8x faster than SAM 2.1 small on the same GPU, flickers
  no more, and is a third of SAM 2.1 tiny's size. By eye (mask-only silhouettes, six
  disagreeing prompts) its errors are blocky background specks and, once, a second person
  next to the subject; the cleanup removes most specks. In two cases it kept the head that
  SAM 2.1 small lost.
- Adding a fixed torso point made agreement worse (EdgeTAM vs SAM with points 4/21 ≥ 0.95): a
  blind point often lands off the subject.

Proposed change to the gates (needs the product owner's approval, it replaces a quality gate): gate 1 below and ADR 0006 gate 4 become (a) the same `matte_ok` decision on ≥ 85% of
prompts, and (b) a blind side-by-side review of the cut-outs where the two models disagree
(IoU < 0.9), by the product owner, on the private footage locally: the phone model must be
judged as good or better on ≥ 80% of them. Model choice: **EdgeTAM + connected-region cleanup**,
unless that review fails it (then SAM 2.1 tiny, reviewed the same way).

**Decision 2026-12-10 (product owner):** the proposed change is accepted. Gates 1 and 2 above
are replaced by (a) the same `matte_ok` decision as SAM 2.1 small on ≥ 85% of prompts (EdgeTAM +
cleanup: 36/42 = 86%, met) and (b) the product owner's blind side-by-side review of the prompts
where the two models disagree (IoU < 0.9): EdgeTAM judged as good or better on ≥ 80%. Gates 3-5
stand. Weights pinned in `analyzer_config.toml` `[models.edgetam]`: the transformers conversion
`yonigozlan/EdgeTAM-hf`, checked tensor for tensor against Meta's `facebook/EdgeTAM` (all 982
tensors equal; 4 point embeddings stacked into one, 4 key/value weights split in two).
On the desktop, transformers' EdgeTAM loads its RepViT image backbone through `timm`
(Apache-2.0), which is not yet an approved dependency: needed for the review and the phone export
(§6 order step 3); the phone itself runs the exported model (LiteRT or ExecuTorch), not timm.
