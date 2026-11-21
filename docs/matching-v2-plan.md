# Matching v2: shots that hold still and belong together

Plan for `engine/footage` (read its `CLAUDE.md` first). Written 2026-11-19 after watching the
trip-footage renders of `himachal_v1`, v1, v3 and v5 (`build/reels/*/`).

## What a viewer sees today
1. **Shaky shots.** The reference holds the camera still and lets the world move (57 of 81
   Himachal slots are `motion.type: static`). Our picks wobble.
2. **No relation between one shot and the next.** Each cut jumps to an unrelated place, angle
   and light; the Reel reads as a pile of clips, not an edit.
3. **Shots that show nothing** (fixed in part on 2026-11-19 by caption words; a blank beige
   wall still got through).

## Why (root causes in the code)
- `features.py` measures "motion" as the mean luma difference between frames 200 ms apart on a
  320 px proxy. That one number mixes camera motion, shake and subject motion, so it cannot
  tell a locked-off shot of moving waves from a shaky walk.
- `scoring.motion_score` compares that number with fixed thresholds (`[motion]` still ≤ 1.5,
  medium ≤ 9) that real handheld footage never reaches (trip deciles 10.7-39): the camera
  motion asked for by `signature.motion` is effectively ignored.
- Every slot is scored on its own. `assign.py` only adds penalties between picks (reuse,
  look-alike, colour jump); nothing rewards two neighbouring shots for belonging together,
  and the variety penalties actively push neighbours apart.
- Interest comes from caption words only (`[interest]`), which miss what captions don't say.

## Changes, in order (each is one PR with tests and a before/after measurement)

### 1. Measure the camera, not the pixels (profile v2: re-analyses every clip once)
In `features.py`, from the same single decode at ≥ 10 fps on the proxy, per frame pair:
- **Global motion** by phase correlation (numpy FFT; no new dependency): dx, dy (and, if
  cheap, scale from a log-polar pass). Camera **path** = cumulative sum.
- **Shake** = high-frequency energy of the path: path minus its smoothed version (e.g. a
  0.5 s moving average), RMS in % of frame width per second. A pan is smooth (low shake), a
  walk with a GoPro is not.
- **Subject motion** = residual frame difference after compensating the global shift: what
  moves in the scene, independent of the camera.
- Store per frame: `cam_dx, cam_dy, shake, subject_motion` (bump `profile.VERSION`; profiles
  re-analyse once; run clip by clip under the 8 GB watchdog).
Calibrate thresholds on the trip set: label ~40 windows by eye (locked-off / smooth pan /
shaky) and pick thresholds that separate them; write them in `match_config.toml` with the
numbers.

### 2. Camera motion becomes a gate where the template asks for it
- `signature.motion.type == "static"` → only windows whose camera path stays within a small
  box (e.g. ≤ 2 % of the frame over the window, shake below threshold) are candidates. This is
  what keeps "objects static" like the reference.
- `pan` → smooth path in the asked direction (`dir`), shake below threshold.
- No window passes → the slot falls back to the steadiest windows and gets a
  `FOOTAGE_WEAK` note ("hold the phone still for 3 s"), never a shaky pick silently
  (root CLAUDE.md §2.6).
- Energy for montage flashes = **subject motion** (things moving in a still frame), never
  camera motion.

### 3. Stabilise programmatically (cheap and big)
4K footage shown in a 1080-wide box has a lot of spare pixels: a Himachal band slot shows
~1440x1080 of a 3840x2160 frame, so the crop can move ±30 % of the shown width without
upscaling. Method (the classic "smooth the camera path" stabiliser):
1. Camera path from step 1 at full analysis rate (≥ 10 fps; interpolate between samples).
2. **Locked-off mode** (slot `motion.type: static`): target path = a constant (the median
   position); **smooth mode** (pans): target = the path low-pass filtered (e.g. 1 s Gaussian).
3. Correction per frame = target - path, clamped to the margin the cover-fit window leaves
   inside the source (and to ≤ 1.25x extra zoom if more is needed: §6 upscale rule; above
   that the window is not stabilisable and falls to the gate in step 2).
4. Write it into the project as data, not pixels: per-frame (or per-keyframe, eased) crop
   offsets, e.g. `slot.source.stabilize: {keyframes: [{tMs, dx, dy}]}` in source-relative
   units. Schema change (owner approval + migration, root CLAUDE.md §4); both renderers stay
   pure functions of the JSON and apply the offset to the cover-fit window (Remotion
   `placeCropped`, phone `coverWindow`); exporters get it as a keyframed transform.
5. Rotation (roll) shake: phase correlation gives translation only; add log-polar rotation
   estimation if trip footage shows visible roll after translation is fixed.
6. Measure: shake rate of the rendered output (re-run step 1's measure on the render) must
   drop below the static threshold for every stabilised slot.
This keeps one decode, one encode (§6): stabilisation is a crop, not a re-encoded file.

### 4. Shots that belong together: learn the relation from the reference
The template already stores reference embeddings of every slot's start / mid / end frame
(`refFrames`). For each cut i → i+1 in the reference, compute `rel_ref = cos(end_i, start_i+1)`:
how related the editor made those two shots (same place / matching shape ≈ high; deliberate
contrast ≈ low). For footage, `rel = cos(end frame of pick i, start frame of pick i+1)`
(stored SigLIP vectors). Add a **pairwise transition term** in `assign.py`:
`-w_rel * |rel - rel_ref|` between timeline neighbours. The Reel then copies the *rhythm of
relations* of the reference, not just each shot.
Requires filling slots in timeline order inside each section (keep the showcase-first order
across sections) so neighbours are known when a slot is chosen.

### 5. Scenes and story order
- **Scenes:** cluster the footage windows by place/time (SigLIP similarity + clip and
  timestamp) into scenes. A section (`music.sections`) draws from 1-3 scenes, in runs:
  e.g. 6-10 montage flashes from one scene before moving on. Replaces "use every file once".
- **Trip order:** within a section, prefer scenes in capture order (the phone knows
  `DATE_TAKEN`; send it in the bundle manifest; GoPro file numbers are a fallback).
- Relax `penalty_asset_share` / `penalty_similar_look` inside a scene run: only the *same
  moment* (`repeat_margin_ms`) and near-identical views (cos ≥ 0.95) stay penalised.

### 6. Judge the picture, not only the caption
- **Zero-shot "worth showing"**: embed a fixed prompt list once with the SigLIP text tower
  (local weights; ship the vectors as a small file, ADR 0006) — positives ("a beautiful travel
  scene", "friends having fun", "a scenic landscape", "delicious food") and negatives ("a blank
  wall", "a blurry photo", "a car dashboard", "the floor", "a close-up of a face cut off by the
  frame"); score each stored frame vector. Replaces / backs up the caption word lists.
- **Subjects whole in frame**: a person box cut by the frame edge (after the slot's crop) or a
  face filling > 60 % of the slot → penalty, unless the slot's `shotType` is `close`.

### 7. Measure every change (no "looks better" without numbers)
`studio/eval/footage/` (new eval, root CLAUDE.md §7):
- **Shake rate**: share of picked windows above the shake threshold (target 0 for static slots).
- **Relation error**: mean |rel - rel_ref| over all cuts.
- **Pair preference**: 30 cut pairs from old vs new renders, rated blind by the owner
  ("which pair flows better"); target ≥ 70 % new.
- **Top-3 hit rate** vs human picks on 3-5 footage sets (the existing plan).
Keep the frame-sheet tool (`ffmpeg ... tile=`) for quick visual checks.

## Order and size
1 → 3 → 2 → 7 (shake measured, stabilised, gated) → 4 → 5 → 6. Step 1 is the base for
everything. Stabilisation (3) comes before the gate (2) because it turns many "slightly shaky"
windows into usable locked-off shots, so the gate rejects less footage (the owner wants
programmatic stabilisation, 2026-11-19). Steps 1-3 remove most of what "looks bad"; 4-5 fix
"makes no sense to watch".

## Rules that still apply
- Continuity: one window of one clip per slot, never stitched (root CLAUDE.md §2.3).
- Never force bad footage: a weak slot says what to film instead.
- Every threshold and weight in `match_config.toml` with a comment and the measurement it
  came from; profiles stay on the phone (ADR 0005/0006); no new dependency without approval.
