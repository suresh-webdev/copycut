# services/footage — user footage → slot matching

Pipeline (root CLAUDE.md §5.2): split footage into continuous shots → candidate windows per
slot → score → global assignment (beam search) → refine cut points to beats → per-slot outcome
(good / usable with adjustments / ask the user for specific footage).

## Status

Only candidate generation exists: `src/aurashot_footage/candidates.py`.
`candidate_windows(shots, slot_len_ms, step_ms, handle_ms)` yields windows that stay inside ONE
continuous shot of ONE asset. This is where the continuity rule is enforced on the matching
side: a shot too short for a slot is skipped, never padded from another shot.

Weights, models, thresholds and beam settings are in `config.toml` — never hard-code them.

## Inputs to design against

Slots come from the template: `slot.signature` (`shotType`, `subject`, `motion`, `colorMood`,
`minContinuousMs`, `refFrames`) and the layer's box. In `templates/himachal_v1.json`:
- 58 montage slots are only 100-133 ms long (3-4 frames); 6 strip slots are tall and narrow
  (about 0.16 x 0.42 of the frame) so subject position inside the crop matters a lot;
  feature slots run 267-1533 ms.
- Almost every slot is a locked-off shot (`motion.type = "static"`); penalise shaky windows.

- 5 cut-out layers (`cutout`) need a matted alpha version of the footage (subject
  segmentation). Linked ones (`cutout.continues`) must use the same footage and moment as their
  slot, extended before or after it — so the matcher has to leave room around that slot's
  interval. The segmentation step and model are not chosen yet.

## Rules

- Output per slot is exactly `{assetId, inMs, outMs}` whose length equals the slot length.
- Assign globally, not greedily per slot (penalties: repeated footage, colour jumps, conflicting
  motion direction).
- Never force bad footage: score, warn, suggest a swap, or say what footage is missing.
- Face/person detection is for quality and framing only; nothing identifying is stored.
- No network imports; runs in isolated workers. Eval: top-3 hit rate vs human picks.
