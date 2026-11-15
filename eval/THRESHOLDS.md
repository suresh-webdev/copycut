# Eval thresholds

Targets are set per eval **after the first baseline run** (CLAUDE.md §8). CI fails if a metric
regresses below its threshold. Every change here needs a one-line reason and the baseline run id.

| Component | Metric | Baseline | Threshold | Fixture set | Since |
|---|---|---|---|---|---|
| Cut detection | % cuts within ±1 frame | — | TBD | himachal | — |
| Cut detection | False cut rate | — | TBD | himachal | — |
| Layout | Region IoU over time | — | TBD | himachal | — |
| Layout | Keyframe error (ms) | — | TBD | himachal | — |
| Text | Text box IoU / OCR exact / font top-3 | — | TBD | himachal | — |
| Transitions | Type accuracy | — | TBD | himachal | — |
| Reconstruction | SSIM / LPIPS (diagnostic only) | — | n/a | himachal | — |
| Footage matching | Top-3 hit rate | — | TBD | 3–5 footage sets / template | — |
| Export | Imports in Resolve; clip count/timing identical | — | must pass | eval/export | — |
