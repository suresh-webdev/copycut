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
| `profile.py` | **Footage profiles (ADR 0004): analyse once.** Each clip's frame features, scene score per frame, SigLIP embeddings, Florence-2 descriptions and per-frame colour sums (`colour.colour_sums`), from ONE decode, stored in `<store>/<sha256>/` (`profile.json` + raw float32 `embeddings.f32`, no pickle) and reused by every later match: a re-match decodes nothing and loads no model. Keyed by content (a renamed copy is reused); `params` holds the analysis settings and a change recomputes. Derived user data: no file names inside, `prune` deletes profiles unused for `[profile] retention_days` (7) at the start of every match. `match --profiles DIR` (default `build/profiles`); library callers must pass the store (tests use a temp folder). |
| `describe.py` | What the footage shows (ADR 0004): Florence-2 base (the analyzer's pinned weights, offline) gives each frame sampled at `[describe] fps` a short caption and labelled object boxes, from frames of the same single decode. Stored raw in the profile; mapping labels to slot facts happens at match time. People are boxes with the model's label only: no face crops, embeddings or identity. Unit tests never load a model (`COPYCUT_MODELS_DIR` points at an empty folder). |
| `features.py` | ffmpeg-only analysis from ONE decode per file (`decode`; 4K decoding is the expensive part, hardware decoder `[sampling] hwaccel`): per-frame brightness, saturation, warmth, blur, motion on a 5 fps proxy, a scene-cut score for EVERY frame, and the 1 fps RGB frames for the content embeddings. `split_shots` cuts at every spike and drops shots under `min_shot_ms`. |
| `candidates.py` | Windows of a slot's length inside ONE shot of ONE asset (continuity rule). |
| `content.py` | "Looks like the reference shot": SigLIP 2 (same pinned weights as the analyzer, offline) embeds the footage at 1 fps with the analyzer's tiling; a window's similarity is the mean cosine of its start/mid/end frames with the slot's `refFrames`, ramped 0.65 → 0.85 (calibrated on trip vs Himachal frames). Needs `make models` and `make embeddings` (→ `build/embeddings/<template>.npz`); without the .npz, matching runs without it. User-footage embeddings stay in memory for the run only. |
| `scoring.py` | `score_window`: similarity (weight 2) + camera motion + technical quality, each 0-1. Colour is NOT scored: the template's `colorMood` comes from the graded reference, and footage is graded after matching (`grade.py`). |
| `assign.py` | Each slot's shortlist takes at most `per_asset` windows from one file (`shortlist`; without it one sharp static clip filled 66 of 76 slots on the trip footage). Beam search over all slots in timeline order; penalises reused footage, one file taking a large share of the slots (`penalty_asset_share`; without it a sharp static night clip filled 38 of 76 slots) and colour jumps between neighbours. |
| `fill.py` | Assignment → project. Slots below `outcome.usable` stay EMPTY with a `FOOTAGE_MISSING` warning describing what to shoot; weaker picks get `FOOTAGE_WEAK`. |
| `grade.py` + `grade_config.toml` | Grading, run after matching (`make grade`). Measured once (ADR 0004): with `--profiles` (default `build/profiles`) each interval's stats come from adding its frames' stored colour sums (`colour.py`: `colour_sums` → `stats_from_sums`, plus `ClipStats`; equal to `measure` on the same pixels to a 1/256 luma bin; numbers only, no thumbnails), so grading decodes nothing; without a profile it reads the interval as before. Step 1, correction: measures each selected interval (levels, median, highlight warmth, near-neutral colour, green/blue share), classifies the light (day / golden / blue_hour / night / flat) and computes a capped correction (white balance, black/white points, midtone gamma toward the Reel's typical brightness). Golden, blue-hour and night keep their warm/cool light (only the green/magenta tint is fixed); night is never brightened; a uniform surface is never stretched. Writes `project.json` (each graded slot and its linked cut-outs get `color_correct`, then the Reel's look), `grade.json` (light, hero, stats, correction, chosen look) and before\|after stills that use the renderer's exact maths. Render with `make render-project PROJECT=build/grade/project.json MEDIA=build/match/public`. |
| `look.py` | Step 2, the creative look: hero = brightest well-exposed clip; every other clip's highlight warmth pulled toward it (not golden/blue-hour/night); ONE daytime look for the Reel from its non-night clips (`golden_warm`, `lush_vivid`, `muted_film`, `clean_airy`, set by eye from the 5 reference Reels) while night clips get `night` (a night look turned daytime sand orange); written as explicit tone tables + saturation in `color_grade`. **Skin protection**: the look is blended back where a pixel is skin-coloured (colour-only mask, no detection); `skin_mask`/`apply_look` MUST match the renderer's `LookFilter` (checked on a real frame: ~1/255). |
| `match.py` | The command. The template is migrated to 1.1 when loaded (edits as presets, ADR 0003). Hard-links (or copies) footage into `public/` under neutral names (`clip_01…`); reads/builds each clip's profile; prints ids, rejection codes and whether the profile was reused only. |

## Not built yet (and what each needs)

- **Content matching, limits**: footage frames are embedded whole (tiled), not cropped to the
  slot's shape, while the reference crops are the slot's visible rectangle. No zero-shot
  `shotType`/`subject` term yet (the image-image similarity carries most of it).
- **Crop fit / subject placement**: a subject detector (RT-DETR via the approved
  torch/transformers stack, weights to pin). Today every slot is centre-cropped, which is wrong
  for the six narrow strips when the subject is off-centre.
- **Cut-outs**: subject segmentation producing an alpha asset. The 5 cut-out layers are left
  empty with a warning; linked ones (`cutout.continues`) must later use the same footage and
  moment as their slot.
- **Beat refinement**: sliding a pick so its action peak lands on the beat. Slot timing already
  follows the template's beats; picks are not nudged yet.
- **Grading, next steps**: no eval yet (looks are set by eye; a tester rating vs ungraded is the
  first baseline). The look family is chosen from colour statistics, so a warm-lit room can read
  as golden hour; a scene model would make the choice and the light class more reliable. The
  skin mask also protects skin-coloured things (sand, wood, brick), which only softens the look
  there. No `.cube` LUT in the export package yet. The light class is statistics only: a bright
  blue sky can read as blue hour and a dim room as night (it then only corrects less).
- **Eval**: top-3 hit rate against human picks on 3-5 footage sets per template.

All three models are new heavy dependencies and need approval in `guardrails.toml`.

## Rules

- Output per slot is exactly `{assetId, inMs, outMs}` whose length equals the slot length.
- A shot must never contain a cut: detect cuts at full frame rate, drop slivers, never merge.
- Assign globally, not greedily per slot.
- Never force bad footage: leave the slot empty and say what is missing.
- Detection is for quality and framing only; nothing identifying is stored.
- No network imports; runs in isolated workers. Every file passes `copycut_media.probe` first.
