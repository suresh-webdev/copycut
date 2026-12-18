# studio/eval/ — benchmarks, metrics, thresholds

No AI component "works" without a passing eval here (root CLAUDE.md §2.8, §7).

## Files

| Path | Role |
|---|---|
| `copycut_eval/cuts.py` | `score_cuts(true_frames, pred_frames, tol_frames=1)` → recall within tolerance + false cut rate (maximum one-to-one matches; never pair nearest first). |
| `copycut_eval/reconstruction.py` | `make recreate`: splits the reference into template inputs, builds a project that replays them through the template, renders it, scores SSIM per frame against the original with ffmpeg. `build_recreation_project` and `parse_ssim_stats` are pure and tested. `--matte FILE` takes the cut-outs' alpha from a matte video (the analyzer's SAM 2.1 `cutout_mattes.mkv`) instead of the difference key; every run also prints SSIM over the template's cut-out frames (`range_ssim`). |
| `copycut_eval/reference_plates.py` | Plans and builds the split: clean plate (title removed with `removelogo`, cut-out subjects replaced by frozen subject-free frames) and alpha cut-outs (difference key). ffmpeg only, no extra Python deps. Assumes the shots under a cut-out are locked-off. When a Reel has no clean frame (text always over footage, a subject on screen for its clip's whole life — most Reels except Himachal), that item stays in the plate with a printed note, so it is drawn twice and the SSIM shows it. Footage edits are already in the plate (it IS the reference): a `negative` is negated back on the plate (`negative_undos`), so the render re-applies it and its timing stays checked; zoom, blur, motion smears (`motionSmear`, `edgeStreak`) and colour filters cannot be undone and are left out of the rebuild (`reconstruction.strip_baked_edits`), with the count printed as not checked: re-applied on the plate a smear blurred it twice (v24 dropped 0.9879 → 0.9875 for a correctly measured whip). Judge smear timing on a real render instead (vertical vs horizontal gradient per frame). A footage box that steps between held sizes (v14's inset, v26's shrinking opener) is replayed one layer per box (`split_held_boxes`), each with its own plate crop and the held mask keys of its span; the first part keeps the slot id, so a cut-out continuing it inside that span stays linked. A 29.97 fps reference keyed at 30 fps (v6 keeps its frame numbers) is first retimed so frame n sits at n/30 s (`frame_timed`: stream copy, timestamps x 1000/1001 in a 1/3000 timebase); read by time, every v6 cut showed the frame before (its negatives at 8 and 12 scored 0.38, now 0.98). A clip's own `opacity` (fades, dissolves) is left out like zoom (the plate already shows it; v13's fade ran twice as fast), and a cut-out with brightness 0 + invert 1 written by hand is a white silhouette like the preset (`is_white_silhouette`: kept white and matted on bright pixels; v8/v13/v15/v18 had drawn it black). |
| `copycut_eval/cutout_compare.py` | Called by `template_compare`: cut-out layers paired with the key's by time overlap (recall, precision, worst start/end frame error, `continues` to the same clip, white silhouette, subject as a diagnostic) and the mask IoU of the analyzer's SAM matte vs the key's difference-key alpha over the key's cut-out frames (skipped when no matte was written). |
| `copycut_eval/panel_compare.py` | Regions vs a key: `compare_panels` (exact frame bounds and boxes to 4 decimals) and `match_panels` (one-to-one, ±1 frame, first-box IoU ≥ 0.9: noise-tolerant; baseline over the 29 travel keys in `THRESHOLDS.md`). |
| `copycut_eval/template_compare.py` + `thresholds.toml` | `make eval`: scores an automatically analysed template against the hand-made key (cut recall and false rate, transition type accuracy and false soft transitions, beat alignment, clip `startBeat` recall (compared through beat times, not indices), text exact match, position, timing, size and font) and fails below the thresholds. |
| `copycut_eval/signature_compare.py` | Slot signatures vs the key (called by `template_compare`): shotType, subject, colorMood, motion type and direction accuracy over clips paired by start frame, plus refFrames embedding sanity from `embeddings.npz` next to the auto template (read with the standard library). |
| `tests/` | Unit tests for the metrics themselves. |
| `THRESHOLDS.md` | Targets per metric. Set only after a first baseline run; every change needs a reason. |
| `README.md` | Fixture and media policy. |

Not built yet: layout IoU over time, footage matching, export checks.
Reconstruction of the AUTOMATIC template: `python -m copycut_eval.reconstruction --template
build/analyze/template.json --out <dir>` (use another `--out` than `build/recreate`, which the
editor reads). 2026-11-17: SSIM mean 0.9936 now that its 5 cut-out layers are rebuilt from
layers (0.9954 before, when the subjects rode inside the clips). Add `--matte
build/analyze/cutout_mattes.mkv` for SAM 2.1 alpha: on the key's cut-out frames the hand key
scores 0.9786 with it vs 0.9857 with the difference key.
Reconstruction baseline (Himachal, hand-made key, all elements rebuilt from layers):
SSIM mean 0.994, worst frame 0.962.

## Benchmark #1 — Himachal

Answer key: `templates/himachal_v1.json` (measured; see `templates/CLAUDE.md`).
Reference video: `templates/videos/template.mp4`, local only.

Getting ground truth out of the key:
- True cut frames = `msToFrame(layer.startMs)` of every `video_region` layer (76 slots;
  the six strips are per-region cuts, not full-frame cuts).
- Region boxes over time = `geometry` clipped by `mask` (when present) at each frame.
- Text truth = the four text layers (content, position, size, start/end frame).
- Known non-reproducible moments are listed in the template's `warnings`; exclude or score
  them separately rather than counting them as analyzer errors.

## Rules

- Metrics are pure functions with tests; scripts that need heavy deps (OpenCV, librosa) declare
  them in `studio/eval/pyproject.toml`, not in service packages.
- SSIM/LPIPS are diagnostic only — pixel similarity does not prove structure.
- Fixtures containing media are never committed; use manifests with ids + checksums.
- No network access from eval code.
