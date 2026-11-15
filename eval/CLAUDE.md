# eval/ — benchmarks, metrics, thresholds

No AI component "works" without a passing eval here (root CLAUDE.md §2.8, §7).

## Files

| Path | Role |
|---|---|
| `aurashot_eval/cuts.py` | `score_cuts(true_frames, pred_frames, tol_frames=1)` → recall within tolerance + false cut rate (one-to-one matching). |
| `tests/` | Unit tests for the metrics themselves. |
| `THRESHOLDS.md` | Targets per metric. Set only after a first baseline run; every change needs a reason. |
| `README.md` | Fixture and media policy. |

Not built yet: layout IoU, text, transitions, footage matching, export checks.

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
