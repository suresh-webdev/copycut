# services/footage — user footage → filled template

Pipeline (root CLAUDE.md §5.2): gate each file → analyse a small proxy → split into continuous
shots → candidate windows per slot → score → global assignment → project with per-slot outcome
(good / usable / left empty with a plain-language note).

## Status

A **baseline matcher** runs end to end: `make match FOOTAGE=<folder> [MUSIC=<file>]` writes
`build/match/` (`project.json`, `props.json`, `public/`, `matched.mp4`). It has NO eval yet
(no human-picked footage sets), so it must not be called "working" in the §2.8 sense: scores
rank candidates, they do not guarantee quality.

| Path | Role |
|---|---|
| `src/copycut_footage/match_config.toml` + `config.py` | Every threshold and weight, with comments. Baseline values, untuned. |
| `profile.py` | **Footage profiles (ADR 0004): analyse once.** Each clip's frame features, scene score per frame, SigLIP embeddings, Florence-2 descriptions and per-frame colour sums (`colour.colour_sums`), from ONE decode, stored in `<store>/<sha256>/` (`profile.json` + raw float32 `embeddings.f32`, no pickle) and reused by every later match: a re-match decodes nothing and loads no model. Keyed by content (a renamed copy is reused); `params` holds the analysis settings and a change recomputes. Derived user data: no file names inside, `prune` deletes profiles unused for `[profile] retention_days` (60, ADR 0005) at the start of every match. `match --profiles DIR` (default `build/profiles`); library callers must pass the store (tests use a temp folder). |
| `describe.py` | What the footage shows (ADR 0004): Florence-2 base (the analyzer's pinned weights, offline) gives each frame sampled at `[describe] fps` a short caption and labelled object boxes, from frames of the same single decode. Stored raw in the profile; mapping labels to slot facts happens at match time. People are boxes with the model's label only: no face crops, embeddings or identity. Unit tests never load a model (`COPYCUT_MODELS_DIR` points at an empty folder). |
| `analyse.py` | `python -m copycut_footage.analyse --video F --out DIR`: one clip → its profile folder (ADR 0005: what the server runs for an uploaded proxy; the API deletes `DIR` once the phone has it). Probes the file first; prints the content key only. |
| `match_job.py` | `python -m copycut_footage.match_job --template T --bundle ZIP --out project.json`: the server's match job (ADR 0005). The bundle is untrusted: `manifest.json` (clip facts: key, duration, size, fps, hdr; 1-200 clips) + one `<key>/` profile folder per clip; only those names are accepted (no zip slip), unpacked size is capped, profiles load without pickle. Assets get neutral ids and their content key as uri, so the phone knows which of its videos each slot uses. |
| `features.py` | ffmpeg-only analysis from ONE decode per file (`decode`; 4K decoding is the expensive part, hardware decoder `[sampling] hwaccel`): per-frame brightness, saturation, warmth, blur, motion on a 5 fps proxy, a scene-cut score for EVERY frame, and the 1 fps RGB frames for the content embeddings. `split_shots` cuts at every spike and drops shots under `min_shot_ms`. |
| `candidates.py` | Windows of a slot's length inside ONE shot of ONE asset (continuity rule). |
| `content.py` | "Looks like the reference shot": SigLIP 2 (same pinned weights as the analyzer, offline) embeds the footage at 1 fps with the analyzer's tiling; a window's similarity is the mean cosine of its start/mid/end frames with the slot's `refFrames`, ramped 0.65 → 0.85 (calibrated on trip vs Himachal frames). Needs `make models` and `make embeddings` (→ `build/embeddings/<template>.npz`); without the .npz, matching runs without it. User-footage embeddings are kept in the clip's profile (`profile.py`). |
| `scoring.py` | `score_window` (ADR 0004 order): the weighted mean of the terms a window has: needs 3, subject 1.5, similarity 1 (a tie-breaker), camera motion 1, technical quality 1, each 0-1; a term without data is left out. `passes_gate`: the quality gate, EVERY part (sharp, exposed, steady) ≥ `[outcome] min_quality`; failing windows are never candidates. Colour is NOT scored: the template's `colorMood` comes from the graded reference, and footage is graded after matching (`grade.py`). |
| `assign.py` | Each slot's shortlist takes at most `per_asset` windows from one file (`shortlist`; without it one sharp static clip filled 66 of 76 slots on the trip footage). Beam search over all slots in timeline order; penalises reused footage, one file taking a large share of the slots (`penalty_asset_share`; without it a sharp static night clip filled 38 of 76 slots), **shots that look like one already used** (`penalty_similar_look`: each window's middle-frame SigLIP vector vs every earlier pick, ramped from `look_from` 0.85, a similar place, to `look_full` 0.95, the same view; the trip Reel had 162 near-duplicate pairs ≥ 0.90, mostly one clip reused) and colour jumps between neighbours. |
| `fill.py` | Assignment → project. Every slot with a window that passed the gate is filled, whatever it shows (ADR 0004: content mismatch is not bad footage); picks below `[outcome] good` get `FOOTAGE_WEAK`. A slot stays EMPTY only when no window passed the gate, with a `FOOTAGE_MISSING` message saying what to shoot. Edits adapt to the footage (`EDIT_ADAPTED`): a cut-out whose slot got a clip without a subject to cut out (`Candidate.needs` < `[outcome] needs_met`) is dropped and the slot's layer says why; the shot still plays. |
| `cutout.py` | **Cut-outs from the user's footage** (ADR 0004): `plan` takes each cut-out's moment from the clip its slot shows (same offset, so `CUTOUT_CONTINUITY` holds) and prompts SAM 2.1 (the analyzer's pinned weights, offline) with the biggest box of the cut-out's kind among the stored descriptions in that interval; `fill_cutouts` tracks it both ways at `[cutout] long_side` and writes a VP9 WebM with alpha at the clip's own resolution (original pixels, matte scaled up; `alpha: true`, `derivedFrom` the clip). Runs at the end of `match` when the SAM and Florence weights exist. A matte is used only if it looks like the subject (`matte_ok`, `[cutout]` rules: mostly inside the subject's widened box, a sensible share of it, stable size across frames; a trip boat clip's mask of sea and sky became a white blob otherwise), and a person is never cut out over another shot on screen that already shows a person (`doubled`: it read as one person twice). Cut-outs not made are removed from the project with a plain-language `EDIT_ADAPTED` note on their slot (`match.drop_unmade_cutouts`; reasons no_slot, no_subject, doubled, bad_matte), never left as empty layers. Derived user media: same place and retention as the project's media. |
| `fit.py` | Needs-first terms from the clip's descriptions: `needs_fit` (the subject the slot's edits need — `copycut_schema.needs.slot_needs` — is there, big enough to cut out when `separable`, and out of `keepClear` areas after the centre cover crop into the slot's box: `to_slot`) and `subject_fit` (what the reference showed: person, people, scenery, object, as a soft preference). Labels are the model's own words, mapped in `[describe.labels]`; face, body-part and clothing labels are ignored. `role_fit`: opening / closing shots from the captions (`[roles]` word lists: a closing prefers sunset, sea, horizon… and avoids road, car, street…; a trip Reel ended on a road and felt unfinished); roles come from `signature.role`, else the slots in the first `opener_ms` / last `closer_ms` (`match.slot_role`); weight `role` 2. `subject_crop`: the slot shows the part of the clip where the subject is — the largest slot-shaped crop centred on the median centre of the biggest box of the needed kind (else any) over the window's described frames, clamped to the frame, set as `slot.source.crop` only when it moves the view by at least `[crop] min_shift` (match `_crops`). |
| `grade.py` + `grade_config.toml` | Grading, run after matching (`make grade`). Measured once (ADR 0004): with `--profiles` (default `build/profiles`) each interval's stats come from adding its frames' stored colour sums (`colour.py`: `colour_sums` → `stats_from_sums`, plus `ClipStats`; equal to `measure` on the same pixels to a 1/256 luma bin; numbers only, no thumbnails), so grading decodes nothing; without a profile it reads the interval as before. Step 1, correction: measures each selected interval (levels, median, highlight warmth, near-neutral colour, green/blue share), classifies the light (day / golden / blue_hour / night / flat) and computes a capped correction (white balance, black/white points, midtone gamma toward the Reel's typical brightness). Golden, blue-hour and night keep their warm/cool light (only the green/magenta tint is fixed); night is never brightened; a uniform surface is never stretched. Writes `project.json` (each graded slot and its linked cut-outs get `color_correct`, then the Reel's look), `grade.json` (light, hero, stats, correction, chosen look) and before\|after stills that use the renderer's exact maths. Render with `make render-project PROJECT=build/grade/project.json MEDIA=build/match/public`. |
| `look.py` | Step 2, the creative look: hero = brightest well-exposed clip; every other clip's highlight warmth pulled toward it (not golden/blue-hour/night); ONE daytime look for the Reel from its non-night clips (`golden_warm`, `lush_vivid`, `muted_film`, `clean_airy`, set by eye from the 5 reference Reels) while night clips get `night` (a night look turned daytime sand orange); written as explicit tone tables + saturation in `color_grade`. **Skin protection**: the look is blended back where a pixel is skin-coloured (colour-only mask, no detection); `skin_mask`/`apply_look` MUST match the renderer's `LookFilter` (checked on a real frame: ~1/255). |
| `match.py` | `match_profiles(template, [(FootageAsset, Profile)], cfg, refs)`: the whole match from profiles alone, reading no media (ADR 0005: the phone keeps the videos and sends facts + profiles); cut-outs need the media and come later. `match`: the local command's path around it (probe, link, profile each file, then cut-outs). The command. The template is migrated to 1.1 when loaded (edits as presets, ADR 0003). Hard-links (or copies) footage into `public/` under neutral names (`clip_01…`); reads/builds each clip's profile; prints ids, rejection codes and whether the profile was reused only. |

## Not built yet (and what each needs)

- **Content matching, limits**: footage frames are embedded whole (tiled), not cropped to the
  slot's shape, while the reference crops are the slot's visible rectangle. `subject` is judged
  from Florence-2 labels and opening/closing roles from captions; `shotType` and actions are
  not scored yet.
- **Crop fit, limits**: the crop follows the subject's median position over the window, not
  its motion (no per-frame panning), and `needs_fit` still scores `keepClear` with the plain
  centre crop.
- **Cut-outs, limits**: no eval yet (mask IoU against hand mattes on user footage). A box prompt
  is weaker than the analyzer's mask prompt (0.40 vs 0.76 IoU on the reference hikers); a cut-out
  not linked to a slot (`continues` unset) is never made. The VP9 alpha file is a lossy
  intermediate (crf 12): the renderer cannot read a lossless alpha format.
- **Beat refinement**: sliding a pick so its action peak lands on the beat. Slot timing already
  follows the template's beats; picks are not nudged yet.
- **Grading, next steps**: no eval yet (looks are set by eye; a tester rating vs ungraded is the
  first baseline). The look family is chosen from colour statistics, so a warm-lit room can read
  as golden hour; a scene model would make the choice and the light class more reliable. The
  skin mask also protects skin-coloured things (sand, wood, brick), which only softens the look
  there. No `.cube` LUT in the export package yet. The light class is statistics only: a bright
  blue sky can read as blue hour and a dim room as night (it then only corrects less).
- **Eval**: top-3 hit rate against human picks on 3-5 footage sets per template.


## Rules

- Output per slot is exactly `{assetId, inMs, outMs}` whose length equals the slot length.
- A shot must never contain a cut: detect cuts at full frame rate, drop slivers, never merge.
- Assign globally, not greedily per slot.
- Never force bad footage: leave the slot empty and say what is missing.
- Detection is for quality and framing only; nothing identifying is stored.
- No network imports; runs in isolated workers. Every file passes `copycut_media.probe` first.
