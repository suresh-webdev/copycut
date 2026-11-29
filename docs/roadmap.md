# Roadmap: remaining work with checkpoints

For any coding agent continuing this repo. Work through the tasks in order. Each task lists
what to build, the files involved, and **checkpoints**: commands whose output proves the task
is done. A task is not done until every checkpoint passes. Do not mark something done on the
strength of code that compiles.

State when this was written: everything below the "Done" line in each folder's `CLAUDE.md` is
built and committed; `make check`, `make guardrails` and `make eval` pass.

## Pick up here (status 2026-11-29)

Goal: replicate the reference templates with users' footage at ~99%: the analyzer matches the
hand keys, the phone renderer matches the web renderer. Measuring tools live in the session
scratchpad (`structure.py`, `cmp29.py`, `heavy.sh` = shared 2-slot queue with an 8 GB watchdog
on this 16 GB Mac); if it was cleared, rebuild them from `copycut_eval.panel_compare` and
`copycut_analyzer.run`. Run heavy jobs one or two at a time, never more.

**Where things stand on main**
- Analyzer, 29 travel keys (`panel_compare.match_panels`, ±1 frame, IoU ≥ 0.9): **526 of 801
  matched, 928 produced: recall 0.657, precision 0.567** (start of 2026-11-29: 524 / 1023 / 0.654
  / 0.512). Details per rule in `studio/eval/THRESHOLDS.md`.
- Phone renderer: every template video layer can be drawn (939/939) once cut-outs use matte
  frames (ADR 0009, `matteFrames`); with the VP9-alpha cut-outs the matcher still writes, 878/939.
  Emulator vs Remotion per segment: 0.975-0.997 SSIM Y (plain-footage control ~0.9875).
- Web text is drawn without macOS font smoothing; reconstructions unchanged (mean 0.9880).

**Ready on branches, not on main (finish in this order)**
1. **Analyzer recall: cuts moved off an effect's onset** (`effects.late_cuts`), branch
   `worktree-agent-ae1a7b635963d24c8`, commit `16e6a39` (rebased onto `cc6ef70`, run.py conflict
   resolved: `late_cuts` then `no_single_frames`). Alone it gave 524 → 532 matched, precision
   0.521, no key losing a match. Checkpoint before merging: run all 29 keys on the combined code
   and confirm ≥ 532 matched with precision ≥ 0.567 and no key losing a match vs main, plus
   `make eval` (Himachal 76/76 cuts, 5/5 cut-outs). The branch tip `5980ae6` is an unverified
   WIP (the next timing rule, started); drop or finish it.
2. **Web text mattes use the bundled fonts**, branch `worktree-agent-a5adddc7422967163`, WIP
   `a4f8c25` (unverified). Bug, measured: a text matte is an SVG data image, which cannot see
   the page's FontFace fonts, so it uses the machine's own fonts (Mac Arial, 4 px taller than the
   bundled Arimo on a 144 px title) while drawn text uses the bundled ones; the phone matches the
   drawn text. Fix: embed the needed bundled face as a `data:` `@font-face` in the matte SVG.
   Checkpoints: matte vs drawn text of the same layer within 1 px (Arial 900, Georgia, League
   Gothic, Impact=Anton), v28 reconstruction not below its recorded value by > 0.001, then the
   phone-vs-web text-matte segments (0.979 / 0.976 today) close to the 0.9875 control.
3. **Analyzer precision: false cuts that split one key clip** (~250 produced regions, the largest
   precision pool), branch `worktree-agent-ac7a70b71a91ce213`, WIP `107dd46` (unverified, just
   started). Patterns: footage that stutters every 3 frames (v11 537-609), montage beats cut twice
   2-3 frames apart (v18, v25, v7), v6 451-681. Only REMOVE cuts, in its own function.

**Next work after that (largest first)**
- Analyzer recall, ~290 misses: transitions the key draws as overlapping clips (~90: v17's mask
  and polygon wipes ~46, tile reveals v8/v32, rect/ellipse wipes v12/v24, smeared dissolves
  v23/v33/v31; each needs its own reveal fit); timing 2-3 frames off (~80: v25's two-frame grade
  before each cut, v18's montage, v31's blends); hard cuts missed under motion or smear (~25:
  v15 126/165, v21 146/249, v23 372/427, v24 269). Unmatched pops: 62 (v7 15, v14 9, v25 6, v21 6).
- Short clips: 67 unmatched two-frame and 49 three-frame clips (montage double cuts, v11 stutter).
- `run.py` is at 495/500 lines: new analyzer logic goes in its own module with one call.

**Cut-outs on the phone (ADR 0009)**
- Done: matte-frames format (schema `matteFrames`, `MATTE_FRAMES` rule), writer with guided
  upscale (`engine/footage/matte.py`), web and Android drawing; one emulator case 0.9893 vs control
  0.9876.
- **Decision needed from the owner:** the model gate. SAM 2.1 small disagrees with itself under a
  slightly different prompt as much as EdgeTAM disagrees with it (ADR 0009 results), so "IoU ≥ 0.95
  vs SAM 2.1 small" cannot select a model. Proposed: same `matte_ok` decision on ≥ 85% of prompts
  (EdgeTAM + connected-region cleanup: 36/42 = 86%) plus a blind side-by-side review by the owner
  of the ~10-15 prompts where the models disagree (judged as good or better on ≥ 80%). Proposed
  model: EdgeTAM (Apache-2.0, 56 MB, 5.8x faster than SAM 2.1 small) + cleanup.
- Then: the matcher writes matte frames instead of VP9-alpha (`cutout.py`); the server's
  preview/render staging, the exporter and the UPSCALE warning learn the folder asset; frame
  alignment for clips not at the Reel's fps (a matte can be one source frame off); tune
  `[cutout] edge_radius` / `edge_eps` (faint streaks where subject and background are equally
  dark); emulator check of the other cut-out cases (moving box, fade + scale, white silhouette,
  held time map, blur, radial smear, 90° turn) and ADR gate 4 (matte frames vs VP9-alpha render
  within 0.005 SSIM); then the model on a real phone (LiteRT or ExecuTorch, new dependency to
  approve; gate 5: a 3 s cut-out in ≤ 15 s, ≤ 1.5 GB).

## 0. Before you start (mandatory)

1. Read `CLAUDE.md` at the repo root in full, then the `CLAUDE.md` in every folder you touch.
   They are the spec and the rules. Section 12 (keeping the codebase lean) overrides habits.
2. Read `COMMIT_CONVENTIONS.md`. Commit messages are checked by a hook.
3. Run the baseline and keep the numbers:

   ```
   make setup
   make check          # ruff, mypy --strict, tsc, pytest, vitest: all pass
   make guardrails     # "guardrails: ok"
   make eval           # "all analyzer metrics meet their thresholds"
   make recreate       # SSIM mean ~0.994 vs the reference
   ```

   `templates/videos/template.mp4` (the reference Reel) must exist locally; it is git-ignored.

**Checkpoint 0:** all five commands succeed. If one fails before you change anything, stop and
report it; do not "fix" it by loosening a test, threshold or guardrail.

### Stop and ask the human before

- adding ANY dependency (Python, npm, Gradle, model weights, system binary). Justify it, then
  it goes into `guardrails.toml` with a reason. Models must be free and open source with a
  licence that allows commercial use for the **weights**, not only the code;
- changing `packages/schema/project.schema.json` (then `make schema`, tests, and a note in
  `packages/schema/CLAUDE.md`);
- touching auth, limits, retention, logging of user data, or guardrails;
- adding a service, package, app or top-level directory (needs an ADR in `docs/adr/`).

### Rules that are easy to break

- Continuity rule: every slot source is ONE asset and ONE continuous interval. Never stitch.
- Never force bad footage: leave a slot empty with a plain-language note instead.
- Logs and CLI output carry ids and counts only, never file names, paths or text content.
- The renderer stays pure: no network, clock, randomness or storage in `engine/renderer/src`.
- After each task: update the folder `CLAUDE.md` you changed, run `make check` and
  `make guardrails`, then make one Conventional Commit per concern.

---

## 0.5 DO THIS FIRST: composable edit blocks instead of one type per edit (agreed 2026-11-18)

**Why.** Each new edit seen on a reference Reel (invert, zoom blur, grid reveal, star wipe...)
has so far added a schema enum value, renderer code and a detector. Users will upload their own
templates with edits we have never seen; the app must take them as DATA, without a code change.

**Design to write up as an ADR (`docs/adr/`) and get approved before coding** (schema change):
1. A small, fixed set of building blocks in the schema, implemented once in the renderer:
   transform keyframes (x, y, scale, rotation, anchor); opacity keyframes; filter keyframes
   (blur, brightness, contrast, saturate, hue, invert, sepia, grayscale); mask shapes with
   keyframes (rect, rounded rect, ellipse, polygon, star, path, tile grid with a reveal order);
   matte from another layer (image-filled text, text behind the subject, cut-outs); blend
   modes; seeded slice offsets (glitch); shape / solid / gradient layers (flash, grid lines,
   frames).
2. Named edits become PRESETS: data files in a registry that compose blocks with parameters
   (`zoom_blur`, `grid_reveal`, `star_wipe`, `flash`, `invert` flash, `sepia`...). A template may
   carry its own presets inline. A new edit = a new preset file, no code.
3. The analyzer FITS blocks per clip / boundary (analysis by synthesis, root CLAUDE.md §5.1):
   motion → transform, brightness/colour changes → filters and opacity, shapes → masks,
   cut-outs → mattes; re-render, measure the residual, flag what is left (never fake it). The
   detectors in `studio/analyzer` (`effects.py`, `grid.py`, `overlay_text.py`,
   `florence_text.py`, region pops, insets) become fast paths that OUTPUT blocks.
4. Migration: `schemaVersion` bump; today's types (`fade`, `dip_to_black`, `zoom_blur`, `glitch`,
   `flash`, `shape_wipe`, `grid_reveal`, `invert`, `grid_lines`, `color_grade` looks, italic)
   map to presets; old projects load unchanged and render identically.
5. Only a genuinely new KIND of block (particles, 3D) ever needs code.

**Checkpoints:**
- ADR approved by the user.
- `make check`, `make guardrails`, `make eval` pass; Himachal `make recreate` SSIM unchanged.
- Every current feature renders pixel-identically as a preset (frame-by-frame test on one
  project per feature: the v2-v5 templates and `engine/renderer/src/lib/transitions.test.ts`).
- A NEW edit (not in the registry) is added as a preset file only, with no code change, and
  renders.
- The analyzer outputs blocks for v1-v5 (`templates/videos/v1-v5.mp4`, local only) and the
  structure render of each matches the original as well as today's.

**Progress (2026-11-18).** ADR accepted (c6e8435). Done: blocks + presets + validation + registry
(cc9474e); renderer draws blocks and shape layers (dc14dac); 1.0 → 1.1 migration, renders compared
frame by frame (01c121a); projects become 1.1 at the API, analyzer and matcher, preset editor
operations, fades still export as clips (0e39852). Checkpoints met: a new edit as data only (an
inline spin-in rendered with no code), identical renders (flash 45 dB, grid lines in a fade
42-50 dB), `make check` / `make eval` pass. **Left:** (a) DONE: the analyzer emits presets itself; (b) DONE (a6a37e9):
schema 1.1 only, per-type transitions/effects removed, Himachal key re-authored (rebuild SSIM
0.994 unchanged); (c) mattes: DONE for text and
shape sources (image-filled text, inverse, windows); animating text/shape sources DONE (text animations,
geometry keyframes, transform/opacity tracks); left: video matte sources and path clips; (d) block fitting for edits no detector knows (§5.1).

**Where things stood before it.** Commits 080967c..5f8b2d9: per-type support for the
v1-v5 edits. What each Reel still misses is listed under "Not yet" in
`studio/analyzer/CLAUDE.md`. Footage for an end-to-end test (user's trip clips, PRIVATE: never
share or commit) is in `build/footage/trip/` (git-ignored).

## 1. MP4 export at the quality bar

**Why:** users need a finished file. Today `npx remotion render` works but ignores HDR footage
and does not enforce the output spec in root `CLAUDE.md` §6.

Build:
- A final-render step: HDR phone footage (HLG/PQ, detected by `copycut_media.probe`) is
  tone-mapped to SDR BT.709 with ffmpeg BEFORE rendering; SDR footage is used as is.
- Output 1080×1920, H.264 High, CRF ≤ 16 (or equivalent), BT.709 colour tags, `+faststart`,
  constant frame rate.
- `make render-project PROJECT=<file> MEDIA=<dir>` and an export endpoint
  (`POST /v1/projects/{id}/export` → job → download) reusing the preview runner pattern.
- An **Export** button in the web editor and the Android editor.

Checkpoints:
- [x] `ffprobe` on the output shows `h264`, profile `High`, `1080x1920`, `color_primaries=bt709`,
      `color_transfer=bt709`, and the `moov` atom before `mdat` (faststart).
- [x] A test with a generated HLG clip (`ffmpeg -f lavfi ... -color_trc arib-std-b67`) proves
      the tone-map step runs and the output is tagged SDR.
- [x] Frame count of the output equals `round(durationMs * fps / 1000)` of the project.
- [x] API tests: export is owner-only (404 for other users, 401 without auth).
- [x] `make check` and `make guardrails` pass.

## 2. Editor export package (DaVinci Resolve first, then Premiere)

**Why:** root `CLAUDE.md` §5.6. Built 2026-11-17 (`make export`); see `engine/exporter/CLAUDE.md`.

Build in `engine/exporter` (dependency to approve: **OpenTimelineIO**, Apache-2.0):
- Project JSON → OTIO timeline: one clip per filled slot with exact in/out, tracks by zIndex,
  cuts and cross-dissolves, beat markers. Use `copycut_exporter.timecode.ms_to_frame` for
  every time so cuts match the renderer frame for frame.
- Adapters: FCPXML (Resolve, Final Cut), FCP7 XML (Premiere), `.otio`.
- What an editor cannot represent (masks, scramble text, cut-outs) is pre-rendered as a
  transparent overlay video (ProRes 4444 with alpha) on the top track.
- Zip: timeline files, overlays, `media/` with originals on relative paths, `text.txt` with
  every text layer, the master JSON, the finished MP4.

Checkpoints:
- [x] Unit tests: for the filled Himachal project, the timeline has exactly as many clips as
      filled slots, and every clip's in/out frame equals `ms_to_frame` of the JSON.
- [x] Round trip: reading the written FCPXML back with OTIO gives the same clip count and
      times.
- [x] The overlay video has an alpha channel (`ffprobe` pix_fmt contains `a`, e.g.
      `yuva444p10le`).
- [ ] **Human step:** import the FCPXML into DaVinci Resolve (free). Record "imports without
      errors, clip count and timing identical" in `studio/eval/export/` and `studio/eval/THRESHOLDS.md`.
      An agent cannot mark this done.

## 3. Content-aware footage matching

**Why:** the matcher ignores WHAT is in a shot and centre-crops every slot. See
`engine/footage/CLAUDE.md`.

Dependencies to approve (free, open source; verify weight licences):
- image embeddings: SigLIP 2 (base) on the server, MobileCLIP on device;
- subject boxes: MediaPipe object/person detection (avoid AGPL detectors such as Ultralytics).

Build:
- Fill `slot.signature.refFrames` for templates: embeddings of each slot's start/mid/end frame
  taken from the reference (store embeddings outside the JSON; the JSON keeps the key).
- New score terms in `scoring.py`: similarity start↔start and end↔end, crop fit (subject box
  inside the slot rectangle), weights in `match_config.toml`.
- Choose `slot.source.crop` per pick so the subject sits inside narrow slots.
- Beat refinement: slide each pick inside its shot so its motion peak lands on the beat.

Checkpoints:
- [ ] An eval set exists: 3–5 footage sets for Himachal with a **human-picked** best segment
      per slot (manifest in `studio/eval/fixtures/`, media NOT committed).
- [ ] `make eval` reports top-3 hit rate per footage set; a threshold is recorded in
      `studio/eval/THRESHOLDS.md` and `studio/eval/copycut_eval/thresholds.toml`.
- [ ] The model-based matcher beats the current baseline matcher on that metric (record both).
- [ ] No pick ever crosses a shot boundary (existing tests still pass).

## 4. Cut-outs on user footage

**Why:** the 5 cut-out layers stay empty for user projects.

Dependency to approve: SAM 2 (small or tiny, Apache-2.0) for video segmentation, or BiRefNet
for single frames. Half precision on GPU; check edges on hair and motion blur.

Build:
- For each linked cut-out (`cutout.continues`), segment the subject in the SAME asset over the
  cut-out's interval and write an alpha asset with `derivedFrom` pointing at the original.
- The matcher must leave room around the linked slot so the cut-out's earlier/later frames
  exist in the same shot.

Checkpoints:
- [ ] `validate_project` passes with filled cut-outs (`CUTOUT_CONTINUITY` never fires).
- [ ] `make recreate` variant that uses the segmentation model instead of the difference key
      on the reference: SSIM on the cut-out frame ranges (5–45, 417–448, 475–489, 593–599)
      is recorded, and is within 0.01 of the difference-key baseline.

## 5. Analyzer beyond one Reel

**Why:** `make analyze` was tuned on the Himachal Reel only.

**Status 2026-11-17 (one Reel):** beat phase (median 29 ms), per-text timing, fade/dip
detection and font matching are built. The AI step (SAM 2.1 + SigLIP 2, `make models`) finds
all 5 cut-outs (start/link/silhouette match the key, mask IoU 0.52 vs the difference key) and
describes every slot (motion 84 %, subject 64 %, shot type 28 % — weak, partly the key's own
inconsistency). The automatic template rebuilds the Reel at SSIM 0.9936 (hand key 0.994).
Every checkpoint below still needs more Reels.

Build (no new dependencies needed for the first three):
- Per-text timing: each text layer gets its own start/end.
- Soft transitions: fit fade (A·α + B·(1−α)) at each boundary; report `fade` with duration
  when its residual beats a hard cut.
- Beat phase: detected beats currently sit about 0.3 s early versus the hand key. Fix and add
  a beat-alignment metric (median |auto − key| in ms) to `template_compare.py`.
- Font match against a curated, licensed font set (render candidates, compare).

Checkpoints:
- [ ] **Human step:** at least two more reference Reels of the same style the human is allowed
      to use, each with a hand-made key in `templates/` (use `templates/authoring/` as the
      model). No scraping; no creator content in git.
- [ ] `make eval` runs every key and passes: cut recall ≥ 0.97, false cut rate ≤ 0.02, text
      exact = 1.0 on all of them, beat alignment median ≤ 50 ms.
- [ ] A Reel outside the family is rejected or flagged with clear warnings, never silently
      turned into a wrong template (add a test).

## 6. Phone flow: import → upload → process → edit

**Why:** the Android app only edits a server-side sample. Root `CLAUDE.md` §5.2 steps 1 and 8.

Build:
- Android: pick a Reel and footage with the system picker; on-device low-res proxies and
  blur/exposure scores; strip EXIF/GPS before upload; upload only the selected intervals of
  originals through short-lived signed URLs (≤ 15 min).
- API: upload URLs, job queue (Redis + RQ: dependency to approve), jobs for analyze, match,
  preview and export; job status endpoint; idempotent, resumable jobs.
- Real sign-in (ID token + Play Integrity) replaces dev tokens outside `env=dev`.

Checkpoints:
- [ ] Unit test: an uploaded test image keeps no GPS/EXIF (`exiftool` or `ffprobe` shows none).
- [ ] API tests: every new route is authenticated and owner-only (IDOR tests).
- [ ] End to end on the emulator: pick footage → matched project → edit → export, with
      screenshots attached to the PR.
- [ ] "Delete my data" removes projects, media, proxies, previews and exports (test).

## 7. Content moderation

**Why:** users upload Reels and footage; adult content must be blocked. Plan agreed in chat:

1. A moderation step runs first on every upload, before any processing.
2. An open-source NSFW image classifier (licence checked) scores sampled frames.
3. Clear violation → delete immediately, warn the user, record a strike.
   Uncertain → hold and send to a human review queue (unless the human decides otherwise).
4. Strikes → warning, temporary block, ban (limits set by the human). Banned accounts get a
   refusal on every API call.
5. Audit log: user id, time, decision, score. No media kept after deletion.
6. Appeals reviewed by a person; report button for public templates; text filter for titles.

**Human decisions needed first:** strike limits, whether uncertain cases are reviewed or
auto-rejected, and a legal check of reporting duties for illegal content.

Checkpoints:
- [ ] Tests with synthetic fixtures (never real adult content) cover: delete on violation,
      hold on uncertain, strike counting, ban enforcement on every route, audit records
      contain no media or file names.
- [ ] Classifier threshold and its false-positive rate on a benign set (beach, gym, dance
      footage the human provides) are recorded in `studio/eval/THRESHOLDS.md`.

## 8. Editor polish (InShot/CapCut-level usability, still a guided editor)

Build:
- Remaining operations from root `CLAUDE.md` §5.3: `snap_to_beat`, `reorder_slots`,
  `add_clip`, `set_color_strength`, `use_template_section` — in
  `copycut_schema.operations` with tests, then in both editors.
- Thumbnails on timeline clips; empty and weak slots clearly marked with what to shoot.
- Faster preview: render only the changed time range and splice, or a lower-res live preview.
- Android: tap through every tool sheet on the emulator (Style, Replace, Timing, Reframe,
  Transition, Remove were never exercised by hand).

Checkpoints:
- [x] Each new operation: pure, re-validated, rejects bad input, undo restores the previous
      version (tests in `packages/schema/python/tests/test_operations.py` and the API tests).
- [ ] Preview after a single text edit is ready in ≤ 8 s on the dev machine (measure and
      record).
      Measured 2026-11-17 (partial re-render from proxies): title edit 11.6 s, one-clip
      transition 6.6 s, full first preview 39 s — with a Docker VM using ~6 of 8 cores. Re-measure
      on an idle machine before ticking.
- [x] Emulator screenshots of every tool sheet before and after applying, attached to the PR.
      (12 sheets, apply + undo, 2026-11-17; screenshots kept out of git: reference-Reel frames.)
- [ ] **Human step:** root `CLAUDE.md` §8 phase 3 is done only when 10 testers finish a Reel
      without help.

### 8a. Fix a wrong cut-out: tap to choose the subject (agreed 2026-11-24)

The matcher can matte the wrong subject (another person, the sky instead of the mountain). The
user fixes it by tapping the right one, or later by text ("10-14 s: cut out the person in the
red and blue shirt"). Schema change approved by the owner; additive optional field, no version
bump.

1. **Schema:** optional `cutout.target` = what the user picked: `{sourceMs, point: {x, y}}` or
   `{sourceMs, box}` in the SOURCE frame's 0-1 units (not output units, so a crop change does
   not move it). `validate.py`: `sourceMs` inside the cut-out's source interval.
2. **Operation** `set_cutout_target {layerId, target}` (`operations.py`, pure, re-validated):
   stores the target and marks the matte stale (the cut-out's alpha asset is regenerated);
   `{layerId, target: null}` goes back to automatic. Several cut-outs on screen at the tapped
   time and no `layerId` → error `AMBIGUOUS_CUTOUT` (the editor asks which).
3. **Re-matte with the target:** `engine/footage/cutout.py` `plan` uses `target` as the SAM
   prompt (point or box at `sourceMs`) instead of the biggest described box, and skips the
   kind/size checks the user overrode; `matte_ok` still runs and a failed matte keeps the old
   one with a plain-language warning.
4. **Attribute picking on existing person boxes:** `pick_subject(frame, boxes, wanted)` (pure):
   for each stored person box, measure the dominant colours of the upper-body band from the
   pixels (named colours from a fixed palette in config, e.g. red, blue, green, yellow, white,
   black), score against the wanted colours, return the best box, or several candidates when
   the scores are close (the editor highlights them and asks). Colour only: no face crops,
   no identity, nothing stored (root `CLAUDE.md` §10). Turns "person in the red and blue
   shirt" into a `target` box.
5. **Android:** in the editor, pause on a frame, "Fix cut-out", tap the subject → the operation
   → re-matte. Where the matte runs: today's SAM 2.1 path (server job / desktop); on the phone
   only once a phone segmenter (EdgeTAM, ADR 0006) is approved as a dependency (licence of code
   AND weights checked) and the phone renderer draws cut-outs.
6. Text ("10-14 s, the mountain") maps to the same operation in §9; "the mountain" is a region,
   not an object: use a point prompt from the tap, or open-vocabulary grounding on the server.

Start after the in-progress cut-out work in `engine/footage` and the `Cutout` schema
(`subjectBox`) is committed: steps 1-4 touch the same definition and `plan`.

Checkpoints:
- [ ] Schema + operation tests: target stored, out-of-interval `sourceMs` rejected, `null`
      restores automatic, `AMBIGUOUS_CUTOUT`.
- [ ] `pick_subject` tests on synthetic frames (two people, different shirt colours; a tie
      returns both).
- [ ] On one real wrong matte from the Japan/trip audit, the target produces the right subject
      (`matte_ok` passes, checked by eye on stills kept out of git).
- [ ] Emulator: tap → re-matte → preview shows the new subject; undo restores the old one.

## 9. Text commands (assistant)

Free, self-hosted model only (e.g. a quantised Qwen-class model; weight licence checked). It
turns a sentence into the operations above; it never writes project JSON.

Checkpoints:
- [ ] An eval set of instructions with expected operations; `make eval` reports the share that
      produce valid, correct operations, with a threshold.
- [ ] Ambiguous instructions produce a question, not a guess (tests).

## 10. Auto mode: the user's own music, no reference Reel (agreed 2026-11-24)

Root `CLAUDE.md` §5.5, phase 6. The user uploads footage and **their own music**; we supply no
music. The app builds a template JSON from the music, then the normal matcher → renderer runs.
Target: the whole loop runs on the phone, offline (ADR 0006).

1. **Style knowledge base** (built by us in `studio/`, from reference templates only): per music
   moment (tempo, section type, energy level/change, beat strength, mood) → the edits used
   (cut rate, which beats get cuts, preset ids + parameters, colour look, text style, shot-type
   order). Stored as preset ids + beat indices, never pixels; only high-confidence or
   human-reviewed templates. Shipped to the phone as data, like templates.
2. **Music analysis on the phone:** beats, downbeats, sections, energy curve, beat-tracking
   confidence. librosa does not run on Android → on-device beat tracker or a short server job
   (dependency decision, ask first). Low confidence → cut on sections/onsets and tell the user.
3. **Pick the music window:** auto-suggest the strongest section (chorus/drop) for the Reel
   length; the user slides it.
4. **Generator:** retrieval (nearest music moments in the knowledge base) + hard rules: cuts on
   beats, slot lengths fit the user's real continuous shots (footage-first, continuity rule),
   only full-quality presets, variety limits. Output is a normal validated template JSON; 2–3
   variants (Cinematic / Energetic / Calm).
5. **Matcher, footage-first mode:** generated slots have no `refFrames`; score on shot type,
   quality, motion, variety and story order (wide → details → people → closing).

Privacy and rights: the user's music is user media (§10 of root `CLAUDE.md`): analysed on the
phone, probed by `packages/media`, uploaded only for a job and deleted after, never used to
build the knowledge base. Upload screen states the user needs the rights; warn that platforms
may mute copyrighted tracks; never redistribute it.

**Can start now (in parallel, small):** make sure every analyzed and hand-made template records
the beat index and preset id of each cut/edit, so the knowledge base is a query over existing
templates later. Everything else waits for phase 6 and an ADR (§12: no speculative code), and
needs dozens of templates per style family before the patterns mean anything.

Checkpoints:
- [ ] ADR accepted (knowledge base format, on-device music analysis choice).
- [ ] Leave-one-out eval: give the generator only a template's music; beat-alignment, cut-rate
      error and preset overlap vs the real edit, with thresholds in `studio/eval/THRESHOLDS.md`.
- [ ] Full loop (music + footage → MP4) runs on a real mid-range phone with no network.
- [ ] Testers rate the variants ≥ baseline (root `CLAUDE.md` §8 phase 6).

---

## Known limits to keep visible

- Analyzer and matcher numbers come from one Reel; do not claim generality.
- The matcher has no eval yet; its scores rank candidates, nothing more.
- Previews: only the frames of changed layers are re-rendered (see the task 8 measurement).
- Editor export: FCPXML clip framing (crop/position/scale) follows the FCPXML reference but is
  unverified until a human imports it into Resolve; the Premiere XML has no framing yet.
- Gill Sans in the Himachal template is a licensed macOS font; other machines fall back.
- Nothing is deployed: `infra/` provisions nothing yet.
