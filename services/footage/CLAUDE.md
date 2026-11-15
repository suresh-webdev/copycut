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
| `src/aurashot_footage/match_config.toml` + `config.py` | Every threshold and weight, with comments. Baseline values, untuned. |
| `features.py` | ffmpeg-only analysis: per-frame brightness, saturation, warmth, blur, motion on a 5 fps proxy (`analyze`), and a scene-cut score for EVERY frame (`scene_scores`). `split_shots` cuts at every spike and drops shots under `min_shot_ms`. |
| `candidates.py` | Windows of a slot's length inside ONE shot of ONE asset (continuity rule). |
| `scoring.py` | `score_window`: colour mood + camera motion + technical quality, each 0-1. |
| `assign.py` | Beam search over all slots in timeline order; penalises reused footage and colour jumps between neighbours. |
| `fill.py` | Assignment → project. Slots below `outcome.usable` stay EMPTY with a `FOOTAGE_MISSING` warning describing what to shoot; weaker picks get `FOOTAGE_WEAK`. |
| `match.py` | The command. Copies footage to `public/` under neutral names (`clip_01…`); prints ids and rejection codes only. |

## Not built yet (and what each needs)

- **"Looks like the reference shot"** (similarity to `signature.refFrames`): an image-embedding
  model. Until then matching uses colour, motion and quality only, so WHAT is in the shot
  (person, animal, scenery) is ignored.
- **Crop fit / subject placement**: a subject detector. Today every slot is centre-cropped,
  which is wrong for the six narrow strips when the subject is off-centre.
- **Cut-outs**: subject segmentation producing an alpha asset. The 5 cut-out layers are left
  empty with a warning; linked ones (`cutout.continues`) must later use the same footage and
  moment as their slot.
- **Beat refinement**: sliding a pick so its action peak lands on the beat. Slot timing already
  follows the template's beats; picks are not nudged yet.
- **Eval**: top-3 hit rate against human picks on 3-5 footage sets per template.

All three models are new heavy dependencies and need approval in `guardrails.toml`.

## Rules

- Output per slot is exactly `{assetId, inMs, outMs}` whose length equals the slot length.
- A shot must never contain a cut: detect cuts at full frame rate, drop slivers, never merge.
- Assign globally, not greedily per slot.
- Never force bad footage: leave the slot empty and say what is missing.
- Detection is for quality and framing only; nothing identifying is stored.
- No network imports; runs in isolated workers. Every file passes `aurashot_media.probe` first.
