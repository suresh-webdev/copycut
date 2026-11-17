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
| Text | Position error (frame heights) | 0.0013 (was 0.0017) | ≤ 0.01 | himachal | 2026-11-16 |
| Text | Timing error, worst start/end (ms) | 0 | ≤ 67 (2 frames) | himachal | 2026-11-17 |
| Text | Font top-1 match (nearest installed candidate) | 100% (4/4) | 100% | himachal | 2026-11-17 |
| Text | Size error, mean relative (diagnostic) | 0.033 | n/a | himachal | 2026-11-17 |
| Text | Text box IoU | — | TBD | himachal | — |
| Transitions | Type accuracy | 100% (75/75) | ≥ 97% | himachal | 2026-11-17 |
| Transitions | False soft transitions (fade/dip where the key cuts) | 0 | 0 | himachal | 2026-11-17 |
| Audio | Beat alignment, median \|auto − key\| (ms) | 29 (42/42 matched, 0 extra) | ≤ 50 | himachal | 2026-11-17 |
| Audio | Clip startBeat recall (same clip, paired beat) | 81.8% (9/11, 0 extra) | ≥ 80% | himachal | 2026-11-17 |
| Reconstruction | SSIM, hand-made key (diagnostic only) | mean 0.994 | n/a | himachal | 2026-11-16 |
| Reconstruction | SSIM, automatic template (diagnostic only) | mean 0.9954 (was 0.9953, 0.992; hand key 0.994) | n/a | himachal | 2026-11-17 |
| Footage matching | Top-3 hit rate | — | TBD | 3–5 footage sets / template | — |
| Export | Imports in Resolve; clip count/timing identical | — | must pass | eval/export | — |

Machine-readable copies live in `copycut_eval/thresholds.toml` and are enforced by `make eval`.

**Caveat on the analyzer baselines:** they come from ONE Reel, and the analyzer's settings were
chosen while looking at that same Reel. They show the method works on this style; they do not
show it generalises. Thresholds were set a little below the baseline for that reason. More
hand-made keys (different Reels of the same family) are needed before trusting them.

**Notes on the 2026-11-17 analyzer metrics** (all from the same single Reel):
- Beat alignment was 116 ms before the tracker was rebuilt (greedy energy follower → log-spectral
  flux + dynamic programming). The remaining ~30-40 ms is a constant lag of the key's beats
  (librosa) behind the onsets our curve measures; it is not corrected with an offset. One
  stretch of 7 beats (10.9-12.9 s) sits ~80 ms off: the music has four near-equal 16th-note
  hits per beat there and the beat phase is genuinely ambiguous from energy alone.
- Text size error rose from 0.006 to 0.033 when sizes started coming from the matched font's
  own proportions instead of an assumed cap height of 0.72 em. Text2image's Gill Sans has
  a 0.70 em ink height, so the auto size (0.0513) is larger than the key's tuned 0.05.
  Diagnostic only until a second key exists.
- Font match covers only fonts installed on the machine running the eval (macOS here).
- Text `position` is now the renderer's layout-box centre derived from the matched font's side
  bearings and ascent/descent (the key was tuned to the same anchor by hand): title x 0.4845 vs
  key 0.484. This is what lifted the automatic reconstruction from 0.9935 to 0.9953.
- startBeat recall (new): the 2 missed key values are intro strips that pop ~3 per beat; the
  analyzer treats cuts closer than half a beat to a neighbour as subdivisions (as the key does
  for the montage). Threshold just below the baseline.
- Dropping the onset at the track's start (rise out of digital silence) removed one extra beat
  at 110 ms (43 → 42 beats) and moved the first four beats from 145/64/29/29 ms to 29/40/6/17 ms
  off the key; the median stays 29 ms.
