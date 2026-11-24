# engine/footage — user footage → filled template

Pipeline (root CLAUDE.md §5.2): gate each file → analyse a small proxy → split into continuous
shots → candidate windows per slot → score → global assignment → project with per-slot outcome
(good / usable / left empty with a plain-language note).

## Status

The matcher runs end to end: `make match FOOTAGE=<folder> [MUSIC=<file>]` writes
`build/match/` (`project.json`, `props.json`, `public/`, `matched.mp4`). The
[footage benchmark](../../studio/eval/footage/README.md) measures shake, cut relations and
scene changes. Human top-3 picks and blind cut ratings are supplied locally.

| Path | Role |
|---|---|
| `src/copycut_footage/match_config.toml` + `config.py` | Every threshold and weight, with comments. Baseline values, untuned. |
| `profile.py` | **Footage profiles (ADR 0004): analyse once.** Each clip's frame features, scene score per frame, SigLIP embeddings, Florence-2 descriptions and per-frame colour sums (`colour.colour_sums`), from ONE decode, stored in `<store>/<sha256>/` (`profile.json` + raw float32 `embeddings.f32`, no pickle) and reused by every later match: a re-match decodes nothing and loads no model. Keyed by content (a renamed copy is reused); `params` holds the analysis settings and a change recomputes. Derived user data: no file names inside, `prune` deletes profiles unused for `[profile] retention_days` (60, ADR 0005) at the start of every match. `match --profiles DIR` (default `build/profiles`); library callers must pass the store (tests use a temp folder). |
| `describe.py` | What the footage shows (ADR 0004): Florence-2 base (the analyzer's pinned weights, offline) gives each frame sampled at `[describe] fps` a short caption and labelled object boxes, from frames of the same single decode. Stored raw in the profile; mapping labels to slot facts happens at match time. People are boxes with the model's label only: no face crops, embeddings or identity. Unit tests never load a model (`COPYCUT_MODELS_DIR` points at an empty folder). |
| `analyse.py` | `python -m copycut_footage.analyse --video F --out DIR`: one clip → its profile folder (ADR 0005: what the server runs for an uploaded proxy; the API deletes `DIR` once the phone has it). Probes the file first; prints the content key only. |
| `match_job.py` | `python -m copycut_footage.match_job --template T --bundle ZIP --out project.json`: the server's match job (ADR 0005). The bundle is untrusted: `manifest.json` (clip facts: key, duration, size, fps, hdr; 1-200 clips) + one `<key>/` profile folder per clip; only those names are accepted (no zip slip), unpacked size is capped, profiles load without pickle. Assets get neutral ids and their content key as uri, so the phone knows which of its videos each slot uses. |
| `features.py` | One FFmpeg decode per clip. A 10 fps grayscale proxy drives NumPy phase correlation, the camera path, high-frequency shake and subject motion after alignment. Full-rate scene scores preserve shot boundaries. |
| `candidates.py` | Windows of the slot's duration within one continuous shot. |
| `content.py` | SigLIP reference frame matching and picture interest from frozen text prompt vectors. Caption words back up visual scoring. |
| `selection.py`, `scoring.py`, `camera.py` | Score shot size, framing, subject, quality and pacing. Static and pan slots use measured camera paths. Translation stabilization writes a crop track when it fits within the source and zoom limit. A motion fallback carries a `FOOTAGE_WEAK` filming instruction. |
| `story.py`, `assign.py` | Pair reference cuts, cluster nearby footage and fill music sections in showcase order. The beam compares the end and start of neighboring picks to the reference cut, favors runs of the same scene in capture order and penalizes reused moments and near-identical views. |
| `soundtrack.py` | Match source action to changes in musical intensity and to transients in the original soundtrack. Movement continuity matters more between accents. Uses the template's beat map when the waveform is unavailable. |
| `fill.py`, `cutout.py` | Write the per-slot source interval, crop, stabilization track and warnings. Cut-outs come from the linked shot at the matching source time. SAM masks that would cover the wrong subject or fail quality checks are adapted out. A person cut-out over a shot that had no person in the reference needs a person-free plate while they meet (`cutout_context.needs_no_person`): ONE rule for both the matcher (prefers a clean plate over exactly that span) and the planner (drops the cut-out as `doubled` otherwise). Over a shot the reference filled with people the pairing is the edit (v26's hikers over hikers) and is kept. On the Japan footage this took `doubled` drops from 11 to 0 across 15 templates. Likewise a slot that a cut-out continues is scored on whether its window has that cut-out's subject at the cut-out's own moment (`lead_span`: its time, or the first frame of a held matte) and of the planner's kind (`lead_boxes`: a typed object for a generic matte over a plate/train shot, head and both sides for a carried person); a window without it scores x `[outcome] cutout_unmade` (the same factor `mask_score` applies to a person on the plate or missing handles). Same Japan audit: `no_subject` 8 → 3 (the 3 are v24 food leads the library has no such shot for). Not yet: `context_mismatch` (person and plate in clashing settings) is a pairwise rule the per-slot score cannot see; it belongs in the beam. |
| `fit.py` | Reads Florence labels, scores the slot's needs and subject framing, and finds the crop that keeps the main subject in view. |
| `grade.py` + `grade_config.toml` | Grading, run after matching (`make grade`). Measured once (ADR 0004): with `--profiles` (default `build/profiles`) each interval's stats come from adding its frames' stored colour sums (`colour.py`: `colour_sums` → `stats_from_sums`, plus `ClipStats`; equal to `measure` on the same pixels to a 1/256 luma bin; numbers only, no thumbnails), so grading decodes nothing; without a profile it reads the interval as before. Step 1, correction: measures each selected interval (levels, median, highlight warmth, near-neutral colour, green/blue share), classifies the light (day / golden / blue_hour / night / flat) and computes a capped correction (white balance, black/white points, midtone gamma toward the Reel's typical brightness). Golden, blue-hour and night keep their warm/cool light (only the green/magenta tint is fixed); night is never brightened; a uniform surface is never stretched. Writes `project.json` (each graded slot and its linked cut-outs get `color_correct`, then the Reel's look), `grade.json` (light, hero, stats, correction, chosen look) and before\|after stills that use the renderer's exact maths. Render with `make render-project PROJECT=build/grade/project.json MEDIA=build/match/public`. |
| `look.py` | Step 2, the creative look: hero = brightest well-exposed clip; every other clip's highlight warmth pulled toward it (not golden/blue-hour/night); ONE daytime look for the Reel from its non-night clips (`golden_warm`, `lush_vivid`, `muted_film`, `clean_airy`, set by eye from the 5 reference Reels) while night clips get `night` (a night look turned daytime sand orange); written as explicit tone tables + saturation in `color_grade`. **Skin protection**: the look is blended back where a pixel is skin-coloured (colour-only mask, no detection); `skin_mask`/`apply_look` MUST match the renderer's `LookFilter` (checked on a real frame: ~1/255). |
| `match.py` | `match_profiles(template, [(FootageAsset, Profile)], cfg, refs)`: the whole match from profiles alone, reading no media (ADR 0005: the phone keeps the videos and sends facts + profiles); cut-outs need the media and come later. `match`: the local command's path around it (probe, link, profile each file, then cut-outs). The command. The template is migrated to 1.1 when loaded (edits as presets, ADR 0003). Hard-links (or copies) footage into `public/` under neutral names (`clip_01…`); reads/builds each clip's profile; prints ids, rejection codes and whether the profile was reused only. |

## Current limits

- Whole-frame embeddings are compared with the visible reference crop. Face-size checks use the
  generic detector's box labels when available. Caption scoring still works without embeddings.
- Stabilization corrects translation. Strong shake, motion blur, roll or a changing viewpoint
  can still require choosing a different moment. Matching can reuse version-4 semantic features
  while rebuilding the camera path; Android refreshes old profiles from the existing proxies workflow.
- Cut-out masks and grading have separate quality limits. The benchmark needs human picks on
  three to five footage sets and an owner-rated blind flow comparison.


## Rules

- Output per slot is exactly `{assetId, inMs, outMs}` whose length equals the slot length.
- A shot must never contain a cut: detect cuts at full frame rate, drop slivers, never merge.
- Assign globally, not greedily per slot.
- Never force bad footage: leave the slot empty and say what is missing.
- Detection is for quality and framing only; nothing identifying is stored.
- No network imports; runs in isolated workers. Every file passes `copycut_media.probe` first.
