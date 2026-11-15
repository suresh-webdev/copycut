# Eval thresholds

Targets are set per eval **after the first baseline run** (CLAUDE.md §8). CI fails if a metric
regresses below its threshold. Every change here needs a one-line reason and the baseline run id.

| Component | Metric | Baseline | Threshold | Fixture set | Since |
|---|---|---|---|---|---|
| Cut detection | % cuts within ±1 frame | 100% (76/76) | ≥ 97% | himachal | 2026-11-16 |
| Cut detection | False cut rate | 0% | ≤ 2% | himachal | 2026-11-16 |
| Layout | Region IoU over time | — | TBD | himachal | — |
| Layout | Keyframe error (ms) | — | TBD | himachal | — |
| Text | OCR exact match | 100% (4/4) | 100% | himachal | 2026-11-16 |
| Text | Position error (frame heights) | 0.0017 | ≤ 0.01 | himachal | 2026-11-16 |
| Text | Text box IoU / font top-3 | — | TBD | himachal | — |
| Transitions | Type accuracy | — | TBD | himachal | — |
| Reconstruction | SSIM, hand-made key (diagnostic only) | mean 0.994 | n/a | himachal | 2026-11-16 |
| Reconstruction | SSIM, automatic template (diagnostic only) | mean 0.992 | n/a | himachal | 2026-11-16 |
| Footage matching | Top-3 hit rate | — | TBD | 3–5 footage sets / template | — |
| Export | Imports in Resolve; clip count/timing identical | — | must pass | eval/export | — |

Machine-readable copies live in `aurashot_eval/thresholds.toml` and are enforced by `make eval`.

**Caveat on the analyzer baselines:** they come from ONE Reel, and the analyzer's settings were
chosen while looking at that same Reel. They show the method works on this style; they do not
show it generalises. Thresholds were set a little below the baseline for that reason. More
hand-made keys (different Reels of the same family) are needed before trusting them.
