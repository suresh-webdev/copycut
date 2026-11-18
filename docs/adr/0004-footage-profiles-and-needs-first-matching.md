# ADR 0004 — Footage profiles (analyse once) and needs-first matching

**Status:** accepted · 2026-11-18

## Context
The matcher (`services/footage`) ranks a user's clips mainly by "looks like the reference frame"
(SigLIP similarity, weight 2) plus motion and sharpness. Two problems:

1. **It matches content, not purpose.** A template is a recipe of edits, timing and layout, not a
   request for mountains. A cut-out slot needs a person who can be cut out; text behind the
   subject needs a subject with free space above; a star mask needs the subject inside the star.
   None of that is checked. `signature.shotType` / `subject` exist but are unused. On the trip
   footage, 7 slots stayed empty although usable clips existed, because none looked like the
   reference.
2. **Every match starts from zero.** Each run decodes every file again (4K decode is the slow
   part), re-embeds it, re-measures quality and re-splits shots, then throws it all away. Trying
   a second template, or re-matching after an edit, costs the same minutes again. Grading
   re-measures the same clips too.

## Decision

### 1. A footage profile, computed once per clip at import
One decode per clip produces a **profile**, stored and reused by every later match:

- shots (cut scores at full frame rate → continuous shots, as today);
- per-frame quality and motion (brightness, saturation, blur, shake, camera motion; as today);
- SigLIP 2 embeddings at 1 fps (as today, now kept);
- **descriptions** from Florence-2 base (already approved) at `describe_fps` (config): a short
  caption and labelled boxes (person, animal, vehicle, food, object…), turned into structured
  per-frame facts: subject kind and count, subject box and size, shot type, setting words,
  action words from the caption;
- the grading measurement and per-clip correction (`grade.py` step 1: levels, white balance,
  light class).

Keyed by a content hash of the file plus the profile version; a new analyzer version
recomputes it. The Android app (phase 3) may compute the cheap parts on the phone; the format is
the same.

### 2. Slot needs and roles
Each slot states what its edit needs, separately from what the reference happened to show:

- **needs**, derived from the slot's edits by a pure function (`slot_needs`, in
  `packages/schema` so the editor can show them): a linked cut-out → a separable subject of the
  cut-out's kind; a text matte or text drawn behind the subject → the subject below the text box
  with that area free; a clip shape → the subject inside the shape; slot length → a continuous
  shot at least that long; a box animation → steady footage. Derived, so they never drift from
  the edits.
- **`signature.needs`** (optional, additive): only what edits cannot tell, written by hand or by
  the analyzer (e.g. "action peak at the cut", a motion direction that must continue).
- **`signature.role`** (optional, additive): `opener | establishing | detail | people | action |
  transition | closer`.

Additive optional fields, so `schemaVersion` stays "1.1" and no migration is needed.

### 3. Matching: needs first, looks last
Per slot × window (still one asset, one continuous interval — the continuity rule is
unchanged):

1. **Gates**: technical quality, length and continuity (as today).
2. **Needs**: how well the window meets the slot's needs (subject kind present, inside the
   region/shape, free area for text, separable for a cut-out).
3. **Role and action**: the window's description vs the slot's role and the reference's action.
4. **Looks**: SigLIP similarity to the reference — now a tie-breaker, not the main term.

Weights in `match_config.toml`, as today. Global beam search unchanged.

### 4. Every slot is filled from the user's footage unless nothing is usable
- Content mismatch is not bad footage: a beach can fill a mountain slot.
- If the chosen window fails a need, **the edit that needed it adapts**, by a declared fallback
  (data, next to the preset): text behind the subject → text in front; cut-out → no cut-out;
  subject outside a shape → re-crop (`set_crop`), else the shape stays. Each adaptation is a
  warning `EDIT_ADAPTED` in plain words, shown in the editor; nothing is silently dropped.
- A slot stays empty only when every candidate fails the gates (blurred, black, too short); the
  note says what to shoot and the user can still force a clip (§2.6).

### 5. Cut-outs on user footage, aimed by the profile
The slot's need says WHAT to cut out; the profile's boxes say WHERE it is in the chosen window.
That box prompts SAM 2.1 (already approved) on the chosen interval only, producing an alpha asset
`derivedFrom` the clip; `CUTOUT_CONTINUITY` keeps it at the same moment as its slot.

### 6. Grading: measured once, applied once
Per-clip correction comes from the profile. The Reel's look (hero, pulled highlights, family)
depends on which clips were chosen, so it is computed per project from the stored numbers
(fractions of a second). Grades stay numbers in the JSON, applied in the final render: nothing is
baked into an intermediate video (decode once, encode once, §6).

## Privacy (root CLAUDE.md §10)
Profiles are **derived data** of user media:
- stored only in the owner's private path, encrypted at rest like the media;
- deleted with the media by the same retention window (default 7 days after export) and by
  "Delete my data" (`delete_all_for`), with deletion tests;
- never logged (ids only), never used for training;
- people: boxes and the label "person" only — no face crops, face embeddings or identity;
  captions are kept as structured facts and the short caption only;
- models self-hosted and offline (Florence-2, SigLIP 2, SAM 2.1 — all already approved);
  no new model.

## Out of scope
Multi-layer looks such as glass text (one edit spanning several layers): a separate decision,
extending ADR 0003 presets to layer recipes.

## Consequences
- Re-matching and trying another template read profiles only: seconds instead of minutes.
- Matching follows the edit's purpose, so unrelated footage still makes a full Reel; fewer empty
  slots, honest notes where an edit adapts.
- Cost: Florence-2 per sampled frame at import (the slowest part; measured in the first build),
  a profile store with retention and deletion, `slot_needs`, two optional schema fields, a
  fallback per need-producing edit, and the scorer rewrite.
- Free-text understanding is limited to what Florence-2 captions and labels; structured facts
  are preferred over free text because they can be measured.

## Checkpoints
- Second match of the same footage to another template: no decode, profile reused.
- Deletion test: media + profile removed by retention and by "Delete my data".
- Eval (`eval/`): top-3 hit rate vs human-picked segments on 3-5 footage sets per template
  (§7), plus needs-met rate and empty-slot count; trip footage on Himachal as the first set.
- Every `EDIT_ADAPTED` fallback renders, and is listed in the project's warnings.
- `make check`, `make guardrails`, `make eval` pass.
