# eval/ — benchmarks, metrics, thresholds

No AI component "works" without a passing eval here (root CLAUDE.md §2.8, §7).

## Files

| Path | Role |
|---|---|
| `copycut_eval/cuts.py` | `score_cuts(true_frames, pred_frames, tol_frames=1)` → recall within tolerance + false cut rate (one-to-one matching). |
| `copycut_eval/reconstruction.py` | `make recreate`: splits the reference into template inputs, builds a project that replays them through the template, renders it, scores SSIM per frame against the original with ffmpeg. `build_recreation_project` and `parse_ssim_stats` are pure and tested. |
| `copycut_eval/reference_plates.py` | Plans and builds the split: clean plate (title removed with `removelogo`, cut-out subjects replaced by frozen subject-free frames) and alpha cut-outs (difference key). ffmpeg only, no extra Python deps. Assumes the shots under a cut-out are locked-off. |
| `copycut_eval/template_compare.py` + `thresholds.toml` | `make eval`: scores an automatically analysed template against the hand-made key (cut recall and false rate, transition type accuracy and false soft transitions, beat alignment, clip `startBeat` recall (compared through beat times, not indices), text exact match, position, timing, size and font) and fails below the thresholds. |
| `tests/` | Unit tests for the metrics themselves. |
| `THRESHOLDS.md` | Targets per metric. Set only after a first baseline run; every change needs a reason. |
| `README.md` | Fixture and media policy. |

Not built yet: layout IoU over time, footage matching, export checks.
Reconstruction of the AUTOMATIC template: `python -m copycut_eval.reconstruction --template
build/analyze/template.json --out <dir>` (use another `--out` than `build/recreate`, which the
editor reads). 2026-11-17: SSIM mean 0.9954 (was 0.9953, 0.992).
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
  them in `eval/pyproject.toml`, not in service packages.
- SSIM/LPIPS are diagnostic only — pixel similarity does not prove structure.
- Fixtures containing media are never committed; use manifests with ids + checksums.
- No network access from eval code.
