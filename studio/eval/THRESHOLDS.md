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
| Reconstruction | SSIM, automatic template (diagnostic only) | mean 0.9936 with its 5 cut-out layers (0.9954 before them, when the subjects rode inside the clips; hand key 0.994) | n/a | himachal | 2026-11-17 |
| Reconstruction | SSIM on the key's cut-out frames (5–45, 417–448, 475–489, 593–599), hand key, alpha from SAM 2.1 matte vs difference key (diagnostic; roadmap 4: within 0.01) | 0.9786 vs 0.9857 (Δ 0.0071) | n/a | himachal | 2026-11-17 |
| Cut-outs | Layer recall / precision (paired by time overlap) | 100% / 100% (5/5, 0 extra) | ≥ 80% / ≥ 80% | himachal | 2026-11-17 |
| Cut-outs | Worst start / end error (frames) | 0 / 3 | ≤ 2 / ≤ 4 | himachal | 2026-11-17 |
| Cut-outs | `continues` link accuracy | 100% (5/5) | ≥ 80% | himachal | 2026-11-17 |
| Cut-outs | White silhouette effect accuracy | 100% (5/5) | ≥ 80% | himachal | 2026-11-17 |
| Cut-outs | Subject label accuracy (diagnostic) | 40% (2/5) | n/a | himachal | 2026-11-17 |
| Cut-outs | Mask IoU, SAM 2.1 matte vs key's difference-key alpha (mean over 95 frames) | 0.509 | ≥ 0.48 | himachal | 2026-11-27 (0.5185 on 11-17; 0.40 while the hero hold failed) |
| Slot signatures | shotType accuracy (SigLIP 2 zero-shot) | 27.6% (21/76) | ≥ 25% | himachal | 2026-11-17 |
| Slot signatures | subject accuracy (SigLIP 2 zero-shot) | 64.5% (49/76); 59.2% (45/76) on 2026-12-26 with the reference frames read in exact colours (61.8% the old way that day) | ≥ 58% (≥ 60% until 2026-12-26, owner approved) | himachal | 2026-12-26 |
| Slot signatures | colorMood accuracy | 44.7% (34/76; was 27.6%) | ≥ 42% | himachal | 2026-11-17 |
| Slot signatures | Camera motion type accuracy | 84.2% (64/76) | ≥ 80% | himachal | 2026-11-17 |
| Slot signatures | Camera direction accuracy (key clips with a dir) | 66.7% (2/3) | ≥ 66% | himachal | 2026-11-17 |
| Slot signatures | refFrames: mid frame retrieves its own slot (top-1) | 100% (76/76) | ≥ 95% | himachal | 2026-11-17 |
| Slot signatures | refFrames: start closer to own end than to any other slot's | 93.4% (71/76) | ≥ 90% | himachal | 2026-11-17 |
| Footage matching | Top-3 hit rate | — | TBD | 3–5 footage sets / template | — |
| Export | Imports in Resolve; clip count/timing identical | — | must pass | studio/eval/export | — |

Machine-readable copies live in `copycut_eval/thresholds.toml` and are enforced by `make eval`.

- V17 strip-layout baseline `v17-structure` measured 25 exact regions. The black-to-black
  buildup and two independent row replacements recovered all 14 measured row intervals in
  `v17-strips`, bringing the full reference to 39/72 exact regions. The strip detector did
  not fire on V7, V8, V10, V18, V25, V28, V32, or Himachal. Existing CI targets are unchanged.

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

**Notes on the slot-signature metrics (2026-11-17, same single Reel):**
- Labels are compared with the key's hand labels, which the key itself rates at confidence
  0.6. The key's wide / extreme_wide split is not consistent (feat_06 "wide" and feat_11
  "extreme_wide" are near-identical vistas), and 22 of the 55 shot-type misses are exactly
  that boundary; 13 more are montage slivers (band opening) labelled `close`. Prompts are
  generic and were NOT tuned on this Reel; one variant (framing words only) was tried and
  scored 6/76, so the first set was kept. Thresholds just under the baseline guard against
  regressions; they are not quality targets.
- colorMood is measured on each slot's own crops now; before, it averaged the whole footage
  box (six strips plus black for every strip). The remaining misses are mostly the thresholds'
  warm bias (neutral/saturated/bright → warm), which the key judges by look.
- Motion: phase correlation on 2x2 quadrants, on frames no higher layer covers (the cut-out
  hikers made feat_03 look like a pan). The missed direction is feat_09's tilt up: measured in
  the right direction but at 0.010 frame widths/s, below `move_rate` (0.03), which is set for
  4-frame montage clips where smaller rates are noise. Montage clips have 3 frame steps, so
  their static/tilt/zoom calls are weak either way.
- Embedding sanity only shows the crops come from the right slot and time; it says nothing
  about how well footage will match.

**Notes on the cut-out metrics (2026-11-17, same single Reel, by the cut-out step):**
- Share thresholds are 0.8: with 5 cut-outs each miss moves a share by 0.2, so they allow at
  most one regression. The flash's end error (3) is real: the measured fade reaches the plate
  at frame 43, the key's hand-set linear fade at 46.
- Subjects: only `foreground` is read from pixels (hikers and hero are reported as
  `foreground`/`object`, the key says `people`/`person`); diagnostic until a classifier is used.
- Mask IoU is bounded by the answer key: the difference key also keys strip edges, the
  foreground clip's own sky (417–430) and the drifting forest behind the flower. Per range:
  hero 0.36, meadow 0.58, hikers 0.76, flower 0.68; the static event area alone scores 0.48
  (SAM gains most on the moving subjects: +0.15 hikers, +0.16 flower).
- Reconstruction with the SAM matte: per range 0.9783 / 0.9799 / 0.9836 / 0.9639 vs the
  difference key's 0.9861 / 0.9844 / 0.9937 / 0.9729. The mean is within 0.01; the hikers
  range alone is 0.0101 below.

## Footage matching

The first comparison uses the 30 trip clips and the Himachal template. The previous graded
Reel is the baseline. Each edit has 76 ordinary footage slots.

| Camera calibration class | Windows | Median shake (% of width/s) | Median path span (% of width) |
|---|---:|---:|---:|
| Steady | 15 | 0.92 | 1.20 |
| Smooth travel or pan | 7 | 0.71 | 13.85 |
| Shaky | 18 | 6.58 | 12.82 |

Four frames per 1.8 s window were inspected. The static gate combines a 2% width path box and
2% width/s shake limit. Eleven steady windows and two smooth travel windows passed. All 18
visibly shaky windows exceeded at least one limit. Paths up to 5% width/s shake can qualify for
translation correction when the crop fits. The first render showed residual movement on shots
that needed larger corrections, which motivated the cap.

| Matching metric | Previous Reel | Matching v2 |
|---|---:|---:|
| Mean cut relation error across 69 cuts | 0.145 | 0.081 |
| Scene changes across 58 adjacent flashes | 42 | 12 |
| Scene counts in sections with footage | 5 / 8 / 7 | 3 / 3 / 3 |
| Mean picture interest (0–1) | 0.344 | 0.402 |
| Mean activity error against the soundtrack, lower is better | 0.207 | 0.153 |
| Action-to-accent fit across 17 eligible shots, higher is better | 0.478 | 0.895 |
| Mean movement jump away from accents, lower is better | 0.050 | 0.037 |
| Static source paths above shake limit, including crop correction | 55 / 69 | 0 / 69 |
| Measurable rendered shots above the shake limit | 11 / 59 | 9 / 61 |

The zero-shake target remains open. Eight of 38 measurable stabilized shots still exceeded the
limit in the final render. The [footage benchmark](footage/README.md) also has 30 blind cut
comparisons with audio. Its owner-rated flow target is 21 of 30. The top-3 hit rate needs human
picks from three to five footage sets.

## Analyzer regions vs the hand keys (baseline 2026-11-26)

Structure-only `analyze` (no models) on the 29 travel references, scored with
`panel_compare.match_panels` (a key region is found when an unused automatic one starts and ends
within 1 frame and its first box overlaps at IoU >= 0.9): **434 of 801 regions, recall 0.54,
precision 0.45** (exact `compare_panels`: 384). Cuts alone: 599 of 760 key cuts within 1 frame,
310 false. Of the regions in the right place at the wrong time, 140 are transitions the key draws
as overlapping clips (95 insets/panels over a clip, 50 wipes/reveals, 20 dissolves, 5 whips) where
the analyzer puts one hard cut, 77 are merged by a missed cut. Weakest: v7 4/29, v18 6/33, v24
1/17, v33 1/15, v12 2/15, v26 2/13. Tried and dropped: discarding pops covered within 130 ms
(20 fewer false cuts, but 2 real panels lost). No threshold yet.

2026-11-27: negatives decided per shot (`effects.invert_windows`: toggles split a shot into
alternating segments, the smaller side is negative; a cut hidden next to a toggle is recovered
when the frames match in neither polarity), and two key errors it found fixed (v33's negative
road frame 13; v6's mountain flank negative at 307-308 with the road cutting in at 309, not
"road_negative" footage at 307): **440 of 801, precision 0.454** (same run on the corrected keys
before: 435, 0.447); only v6, v14 and v33 change. Negative frames vs the keys: v33 4/7 with 11
extra -> 7/7 with none, v6 11 extra -> none, v14 8/16 -> 10/16 (its stylised red negatives
and v6/v21/v25's partial ones are not plain inversions).

2026-11-27, insets (`insets.py`: a rectangle of changed pixels popping over a running clip, kept
only on the frame's halves/thirds/quarters or centred, textured before and after, and bordered at
both ends of its life on a 4x grey frame): **462 of 801, 987 produced, recall 0.577, precision
0.468** (before, on the same keys: 440, 969, 0.549, 0.454). Only five Reels change: v13 10/32 ->
18/40 and v6 23/50 -> 32/59 (all 8 ring cells each), v7 4/55 -> 7/52 (rows 75/82/86-100; the six
false cuts at their washed-out frames merged), v14 15/50 -> 16/51 (centred inset 272-278), v8
7/40 -> 8/43. 26 insets, 20 matched; the other six are real rectangles the keys draw otherwise or
box differently (v13's centred photo 284-294, v6's 229-234 at IoU just under 0.9, v8's centred
cell 92-96 and half-boxes 196-219). No inset on the other 24 Reels. Two key errors found by it
and fixed with frame evidence (per-cell share of changed pixels, both Reels alike): v6's and
v13's ring cells arrive washed out at 53/54, 59, 64, 69, 75, 80, 85, 90 and leave one per frame
at 95-102 in the order they came; the keys had starts up to 3 frames late and ends up to 5 late
(v6's last cell 107, nothing changes after 102). Their reconstruction is unchanged (v6 0.9801,
v13 0.9738). What separated real insets from look-alikes, measured over the 29:
- raw rectangle events alone: 62 of 165 key partial starts with 195 unexplained events;
- a border test on the 160 px proxy did not separate anything (cells 0.2-1.4, tiles 0.2-1.4:
  at that size texture steps are as large as the border); on a 640 px frame, mean over the
  inner sides of (median step across the edge / steps around it, capped at 4), median of 3
  frames at each end: kept insets >= 2.67 at both ends, tile reveals of ONE incoming picture
  (v8, v32) <= 2.05 at the end, when their neighbours are in;
- flat boxes (v14's red bar and white bands), dark surroundings (cuts inside v16/v25/v28/v31's
  letterbox) and off-layout boxes (v17's diagonal strips, v7's strip-built inset, v12/v15/v21
  subjects) are dropped before that.
Still missed: v7's rows 177-224 (border 1.5-2.4 over a base that is itself diagonal panels,
and they end under diagonal slices, not a cut), its four small windows (they shift as each is
added) and centred insets 45/236 (built from strips, or arriving with a cut-out flash), v26's
corner panels (off-layout x, three of four pops under the fill, no clean leave), v13's and
v6's 225 insets (arrive on a cut), v14's 98 and 187 (arrive on a cut), v29's 1/3 + 2/3 split
(both change at once: a cut). No threshold yet.

2026-11-28, frame timing (`[ingest] max_drift_frames = 1.0`, studio/analyzer/CLAUDE.md "Frame
timing"): `analyze` counted frames at the rounded rate, so v10 (29.787 fps, 315 frames in
10.575 s) ran up to 2 frames ahead of its key and its soundtrack by the end. It is now resampled
to real time on the 30 fps grid: v10 regions 17/26 -> **26/26**, cuts within 1 frame 18/26 with 8
false -> 26/26 with none (all 26 on the key's frame), duration 10500 -> 10567 ms (the key's).
Total **471 of 801, 987 produced** (462 before). v6 (29.97) and v34 (30.0017) end within a frame
of the grid and keep their frame numbers: templates byte-identical to before, as are v7, v8 and
v9 (whole-rate references take the same path as before; the other 23 were not re-run). Tried the
other way: resampling v6 too puts its cuts from frame ~500 one frame after the key's (504/529
-> 505/530, exact hits 35 -> 34, duration 22733 vs the key's 22700), and re-encoding v34 only
changes one false cut (9 -> 8) through compression noise. The threshold sits between two
references (0.68 and 2.3 frames of drift); 1.0 is the cut tolerance, not a fitted value.

2026-11-27: cuts the spike rule cannot see (`cuts.recovered_cuts`): the last frame of a busy
run (a whip or burn that stops on the cut) and the empty beats of a montage cadence. **481 of
801, 999 produced: recall 0.600, precision 0.481** (before: 440, 969, 0.549, 0.454). Region
starts vs key starts with `score_cuts`: 636 of 763 within 1 frame, 330 unmatched (before: 606,
330). Per Reel (matched/produced): v18 6/48 -> 13/55, v20 42/55 -> 56/63, v28 11/16 -> 18/20,
v25 18/50 -> 20/53, v27 22/41 -> 25/43, v32 9/20 -> 12/22, v15 23/41 -> 25/42, v6 23/50 ->
25/51, v24 1/11 -> 2/13; no Reel loses a region or gains an unmatched start. Tried and dropped:
the run-end rule at likeness 0.85 (3 more of v25's burn cuts, but v12's 442 becomes a cut: a
sepia grade lifting three frames after the real one). Still missed: v24's leads (the next
shot's subject slides in sharp and the background follows over 3-5 frames: 30, 75, 284, 303
show no single-frame evidence; 99, 121, 205, 248 are the least-alike frame of their run, a
rule that found 15 key cuts and 4 false ones offline and was not built), v18's 80 and 84
(after the last found cut of the cadence); v10's last 8 were a frame-timing drift, fixed by the
frame timing rule above.
With the insets and the frame timing rule (all three on main, 2026-11-28): **512 of 801, 1017
produced, recall 0.639, precision 0.503** (insets alone 462/987, + cuts 503/1017, + v10's timing
26/26); the gains add up Reel by Reel and no Reel loses a region.

2026-11-28: cuts inside a smear on both sides (`cuts._lead_cuts`, v24's leads). The frame, the
one before and the one after each change half the band (`lead_busy`); the picture is another
one on that frame (`lead_likeness`) and holds on the next (`lead_holds`); a streak of unlike
frames gives its last frame, and nothing when it already holds a cut. A found cut where the
picture stays, 2-6 frames from a cut that changes it with the band busy between and no other
cut that close, is part of that transition and is dropped. **524 of 801, 1023 produced: recall
0.654, precision 0.512** (before: 512, 1017, 0.639, 0.503; both measured the same day, one Reel
per process). Per Reel (matched/produced): v24 2/13 -> 8/15, v19 11/22 -> 15/25, v30 5/26 ->
6/26, v33 2/18 -> 3/18, v26 2/18 -> 2/20 (its two new starts are key starts, their ends are
not), v6 34/60 -> 34/59; no Reel loses a region or gains an unmatched start (v24's go from 6 to
4, v30's 15 to 13, v33's 7 to 6, v6's 15 to 14). Cuts added: 14, all key cuts (v24's 99, 121,
205, 248; v19's 362, 370, 378; v26's 141, 279; v30's 149, 314; v33's 168; v14's 4 and v22's
168 change no region); dropped: v24's 182 and 201 (the lead arriving), v30's 247 and 283,
v33's 172, v6's 414, v22's 165, none a key cut. `lead_likeness` 0.66 has a thin margin: the
cuts read at most 0.65, v6's 344 (fast footage) 0.69 and v19's 355 (same shot) 0.72; at the
run-end rule's 0.75 both become false cuts. Tried and dropped: the least-alike frame of a busy
run (picks 204, the outgoing smear at its strongest, not v24's 205), and every unlike frame of
a busy run without the hold and streak tests (offline at 0.75: 62 at key starts, 139 not). Still missed on v24 (8 of 17 regions, 11 of 17 starts): 30, 75, 284
and 303 are wipes (overlapping clips, no single frame), 269 keeps a likeness of 0.86 (river to
river under a full smear), and the false cuts at 19 and 313 (a wipe ending), 56 (inside a
wipe) and 334 (the smear clearing 3 frames after 331, one frame at 0.248 of the band, under
`cut_fraction`) remain. The motion-smear windows on the clips either side are not written yet.

2026-11-29, precision: pops that are not panels (`spurious.layout_panels`). Of the 1023 regions
produced on main (524 matched), 157 were column pops and 13 of them matched a key region (7
more sat in the right place at another time). A pop is now kept when its sides sit on the frame
edge, a half, third or quarter of the width (2.5%), when its shot's pops tile the frame edge to
edge (gaps under 10%: Himachal's six strips, v7's seven, v21's five), or when it is at least
85% wide (a clip with margins); a panel popping the same columns again within 3 frames arrived
washed out and starts on the last pop (v15's and v18's thirds, v7's halves). **525 of 801, 948
produced: recall 0.655, precision 0.554** (before: 524, 1023, 0.654, 0.512; one Reel per
process). Pops 157 -> 82, all 13 matching ones and the 7 right-place ones kept. Per Reel
(matched/produced): v15 25/42 -> 26/33 (its base clip now ends where the third panel settles),
v7 7/52 -> 7/42, v18 13/55 -> 13/46, v8 8/43 -> 8/35, v27 25/43 -> 25/35, v21 3/20 -> 3/13,
v12 2/32 -> 2/27, v34 9/19 -> 9/14, v30 6/26 -> 6/23, v20 56/63 -> 56/61, v26 2/20 -> 2/18,
v32 12/22 -> 12/20, and one fewer on v14, v23, v25, v33, v6; no Reel loses a match. Himachal
eval unchanged (76 cuts, 6 strips, 5 cut-outs). Tried and dropped: (a) a side shared with a
neighbouring pop instead of tiling: Himachal's third and fourth strips measure 0.465 and 0.539
at their dark sides, share nothing, and the eval lost 2 strips and 2 cut-outs; (b) turning a
dropped pop's frame back into the cut the detector had: +2 key cuts on v18 (4, 48), but v21's
404-536 splits at a subject swap (413) and loses its match. Still unmatched: 62 pops (v7 15: its
strip-built windows; v14 9; v25 6; v21 6: slices the key draws as one clip), and what is
not a pop: 44 one-frame clips (no key region lasts one frame), ~270 pieces of key clips split
at false cuts, ~40 clips merged over a missed cut.

2026-11-29, precision: no one-frame clips (`spurious.no_single_frames`, after the hidden cuts).
No key region lasts one frame (877 regions over the 29 keys and Himachal; the shortest lasts
two), while 25 produced ones did after the pop rule, none matching. Of two cuts on consecutive
frames the earlier goes (the frame between is a blend or smear; the keys cut on the later one
in 15 of 18 cases, the rest are within tolerance), as does a pop on the frame before a cut;
frames inside a negative window are left to effects.py. **526 of 801, 928 produced: recall
0.657, precision 0.567** (before: 525, 948, 0.655, 0.554). Per Reel (matched/produced): v31
18/40 -> 19/31 (key 73-124 now matched), v14 16/50 -> 16/47, v27 25/35 -> 25/33, v30 6/23 ->
6/21, and one fewer on v12, v18, v19, v33; no Reel loses a match; Himachal eval unchanged.
Tried and dropped: also dropping a cut on a band's second frame (the band's start cannot
move): v19's second clip then starts at 8 where its key has 10 and loses its match (the cut at
9 is within tolerance). 5 one-frame clips remain (band edges, negative windows).

2026-11-29, cuts on an effect's onset (`effects.late_cuts`, `[effects] late_cut_same` /
`late_cut_frames`): a detected cut whose frame still correlates >= 0.8 with the frame before
(16x12 luma grid: a flash or grade starting on the outgoing shot changes as many pixels as a
cut) moves to the frame, at most 2 later and before the next boundary, that matches the frame
before in neither polarity (|corr| <= `invert_cut_corr`). **532 of 801, 1021 produced: recall
0.664, precision 0.521** (before: 524, 1023). Per Reel: v14 16/51 -> 21/51 (its cuts 50, 70, 112,
246, 330 and 350 land one frame later; at 70 the flash starts on the old shot, 71 is the new one), v22 17/28
-> 18/28 (143 -> 145), v23 17/28 -> 18/28 (95 -> 97), v26 2/20 -> 3/20, v31 18/40 -> 18/39,
v34 9/19 -> 9/18; the other 23 are unchanged and none loses a region. Offline on the cached
grids the thresholds are flat (same 0.7-0.9 and reach 1-3 frames: +5 to +8 regions on the keys as they were a day earlier). Tried and
dropped, all offline against the keys: a cut wherever the grid correlation breaks between two
steady stretches (4 key cuts, 2 false: +3 regions for +6 produced); one-frame fades
(`[transitions] min_frames = 1`: 2 more fades, v31's and v33's short dissolves fit the linear
blend at residual ratios 0.35-0.97, limit 0.25); insets as an interior rectangle of changed
grid cells with a still border (1 of the 12 missed insets, 3 false).

The numbers above were measured without the one-frame rule. Merged on top of it (2026-12-07,
all 29 keys): **535 of 801, 920 produced: recall 0.668, precision 0.582** (before: 526, 928,
0.657, 0.567). Per Reel: v14 16/47 -> 22/42, v22 17/28 -> 18/27, v23 17/27 -> 18/27, v26 2/18
-> 3/18, v31 19/31 -> 19/30, v34 9/14 -> 9/13; no Reel loses a match; Himachal eval passes.

2026-12-07, motion is not a cut (`spurious.motion_not_cuts`, `[cuts] same_picture` 0.97 /
`same_goes_on` 0.6 / `same_holds` 0.9): **544 of 801, 874 produced: recall 0.679, precision
0.622** (before: 535, 920, 0.668, 0.582). Per Reel (matched/produced): v6 34/58 -> 35/52, v11
21/31 -> 21/23, v12 2/26 -> 3/21, v18 13/45 -> 14/39, v19 15/24 -> 17/21, v23 18/27 -> 19/25,
v28 18/20 -> 19/19, v31 19/30 -> 21/25, fewer produced on v7, v13, v24, v26, v30, v33; no Reel
loses a match; Himachal eval unchanged (76/76 cuts, no false cut).

2026-12-07, cuts after a white-out (`effects.cuts_after_whiteout`, `[effects] whiteout_bright`
220 / `whiteout_flat` 30 / `whiteout_reach` 1): **548 of 801, 868 produced: recall 0.684,
precision 0.631** (before: 544, 874, 0.679, 0.622). Only v25 changes: 20/52 -> 24/46. Offline,
220-235 brightness with spread 15-30 cost no Reel a match; spread 35 did (v15, v18). Tried and
dropped, offline: moving a cut past a 2-frame black-and-white grade (neutral chroma between
coloured frames; also fires on black-and-white footage: v6, v9, v17 lose matches, and the only
safe setting adds 1) and moving it to the least correlated of the next 2 frames (no gain).
Not tried again: v31/v33's 2-frame dissolves, which the keys draw as overlapping clips.

2026-12-07, slanted wipes from black (`wipe_bands.py`, `[layout] wipe_*`): **561 of 801, 873
produced: recall 0.700, precision 0.643** (before: 548, 868, 0.684, 0.631). Only v17 changes:
39/53 -> 52/58; both wipes' 7 bands start and end on the key's frames. The detector fires on no
other of the 29 references, so it is proven on one Reel only. v17 reconstruction of the automatic
template over the wipes (frames 110-163 / 297-349): SSIM mean 0.9787 / 0.9825 -> 0.9916 / 0.9918,
worst 0.90 / 0.92 -> 0.985 / 0.986. Himachal eval unchanged.

2026-12-07, thirds taken over in turn (`wipe_bands.detect_columns`, `[layout] column_on` 0.60 /
`column_off` 0.15): **566 of 801, 877 produced: recall 0.707, precision 0.645** (before: 561,
873). Only v17 changes: 52/58 -> 57/62. It also detects v6's and v15's column reveals, which
other paths already emit and are left alone. Open: the keys describe the same effect as narrow
boxes (v6, v15) and as masked full-frame clips (v17); v6's three columns miss for that alone.

2026-12-07, an inset's margins must be the dark background (`layout.inset_columns`, `[layout]
inset_lit` 0.05): **576 of 801, 877 produced: recall 0.719, precision 0.657** (before: 566,
877). `narrow_insets` had shrunk full-frame clips with dark sides to narrow boxes: of 36 boxes it
narrowed on the 29 keys, 35 are no longer narrowed. Per Reel (matched): v6 +1, v8 +1, v14 +1,
v20 +2, v25 +4, v32 +1; no Reel loses one. v3's three framed photos (no key) are still narrowed.

2026-12-07, a flicker is not a cut (`spurious.motion_not_cuts`, `[cuts] flicker_change` 0.6 /
`flicker_reach` 6 / `flicker_holds` 0.7): **580 of 801, 869 produced: recall 0.724, precision
0.667** (before: 576, 877). v6 36/52 -> 38/49, v11 21/23 -> 22/22, v18 14/39 -> 15/35; no Reel
loses a match; Himachal eval unchanged. This reverses one earlier test expectation: a one-off
spike on an unchanged picture was kept as a match cut. Of 108 false cuts before it, 47 are 2-3
frames from a key cut (timing). Tried and dropped, offline: merging every unchanged-picture cut
(v12 and v24 lose matches at their wipe edges) and merging colour / black-and-white flicker (no
gain, v14 loses one).

2026-12-07, transition fitting, offline, nothing adopted (580 of 801 stays). The keys' soft
transitions are four problems: rectangle wipes (13 pairs: v12, v24; soft moving edges), smeared
dissolves (12: v31, v33), plain dissolves (8: v23, v33, v21) and tile reveals (8: v8, v32, v9).
v23's dissolves ramp cleanly but cause no change spike, so the fade fit never runs on them.
Scanning every window of 4-20 frames for a blend of two frozen frames cannot tell them from
camera motion: of 12 key dissolves the strict settings find 1, the loosest 4 with 252 false
windows. Keeping the outgoing clip 2 frames past a cut whose frame is a blend: +1. A learned
shot-transition model (TransNetV2, root `CLAUDE.md` §5.1) is the next thing to try; it is a new
dependency and needs approval.

2026-12-07, TransNetV2 (offline on the 29 references, CPU ~108 s in all), not adopted. As a cut
detector alone it is far below ours: 501 of 762 key cut starts at its loosest (extra 140), ours
680 (extra 156). It does locate dissolves (17 of 20; tile reveals 0 of 22, rect wipes 2 of 13).
Region matches on top of 580: splitting a clip where it runs 4+ frames and we have no boundary
+8, no key loses (879 produced); adding its hard cuts >= 0.8 as well +9 net (v14 loses one);
dropping our cuts it does not see -24 or worse. Thresholds were tuned on the same 29 keys, so +8
is an upper estimate. Not worth a new dependency whose weights licence is also unclear: code is
MIT, the weights sit in that repo with no statement of their own, and the training videos
(ClipShots, TRECVID) carry no commercial terms. Tested with a third-party PyTorch conversion,
not checked against the author's weights.

2026-12-07, timing misses (54 regions 2-3 frames off), offline on the 580 outputs, nothing adopted.
Mostly two cuts 2-3 frames apart around a short effect, with the key keeping one of them; which one
depends on the effect, and slivers that must stay look the same to simple measures. Best rules:
merge into the next clip (3 frames or fewer, next 6+, correlation >= 0.4) +3 (v22, v24, v27);
merge a partly burnt-white frame back +2 (v13 only); merge when the old picture returns 0 net.
All rest on a handful of cases. v6 frame 296 and v8 frame 291 look 2 frames late in the keys:
the new picture starts at 294 and 289 (keys unchanged). Correction: v31/v33 key clips do not run
hidden under the next one. The next clip fades in over them (`tracks.opacity`), so there is no
scorer artefact and no 586; counting only visible frames changes nothing. In v33 the fade is
plainly visible; in v31 the reference finishes it 1-2 frames before the key does.

2026-12-07, two unseen references (`travel-references/test1.mp4`, `test2.mp4`, local; shot changes
marked by eye before the run, no keys). Shot changes found: test1 48 of 49 (one extra), test2 21
of 26 (no extra), 92% together, against 89% of cut starts on the 29 keys. Missed: test1 frame 309
(dark shot); test2 199/212/222 (glitch), 393 (tile reveal), 465 (dissolve). Text: 1 of 4 right
(animated title read as junk, both corner labels missed, junk strings added). test2's fade to
black is written as a shrinking mask, with no warning. Reconstruction SSIM (0.990, 0.994) cannot
see missed cuts. About 40 s per Reel.
Correction (2026-12-08): `test1.mp4` is byte-identical to `templates/videos/v16.mp4`, a practice
Reel, so it was not unseen and the 92% is withdrawn. Unseen results are test2 (21 of 26) and a
third reference, test3, marked the same way before its run (37 of 43, 86%, all 6 white flashes).

2026-12-08, endings, tile reveals, text gate and blur transitions: 29 keys **582 of 801, 873
produced** (before: 580, 869), Himachal eval unchanged. Blur on the keys is weak: about 1 in 5 of
their blur frames found and 1 in 3 detections on one (prototype without the mostly-black-frame
skip). Of 14 sampled detections with no key blur, 8 were real swipes or zoom blurs the keys do
not record; the others were soft or dim shots and wipes over black (now skipped). Thresholds are
starting points tuned on these Reels, so each blur carries LOW_CONFIDENCE.

2026-12-10, cuts inside busy footage (`cuts._dip_cuts`, `[cuts] dip_*`): 29 keys **592 of 801,
877 produced: recall 0.739, precision 0.675** (before, flashes on wipe bands and bars included:
587, 870). Of 18 key hard cuts with no boundary within 2 frames, 6 broke the picture on one frame
while the band was already busy (likeness to the frame before -0.04 to 0.66, neighbours 0.75+).
Offline on the cached signals: 7 key cuts added, 1 extra (v12's sepia lift at 441); without the
two-frame hold v6's and v14's white flashes came too. Rerun of the 9 Reels it touches: v12, v22
(+2), v23, v30 gain a region, v8 adds 2 unmatched. Himachal eval unchanged (76/76, no false cut).
Still missed: v15 126/165, v23 372, v19 130 (the picture never breaks: dissolves or smears the
keys draw as cuts), v21 146 and v17 359 (no change in the band: likely key errors).

2026-12-08, black-and-white (`mono.py`), per frame on the 29 keys: 146 key grey frames, 127
found, 74 on both (recall 0.51, precision 0.58). Of the extra frames most are real: v13 7-12 and
v14's washed-out grey shots, which the keys ramp to 0.85 only. Missed: tinted grades with a red
subject or title kept in colour (v12, v18, v23), which no colour-spread threshold separates from
dull colour footage. Bright arrivals (a clip starting up to 1.7x brighter, keys v30, v7, v19):
50 of 353 other clip starts are as bright, and v30's keyed arrival at 124 starts darker, so they
are not detected. White flashes were already found (v9, v14, v18, v25).

2026-12-08, edge band flashes (`effects.band_flashes`): 4 found on the 29 keys + test2/test3,
v14 162 and 167 matching the key's band layers, v7 79 and 84 real washed-out strip arrivals the
key leaves out; v14's 2 and 18 missed (see the analyzer notes). The 15% minimum height drops a
white cut-out along v13's bottom edge.

2026-12-08, outward-filling wipes and their flashes (`wipe_bands`): v7 7 -> 12 of its key regions
(40 -> 37 produced), its five diagonal band flashes on the key's frames, the wipe ending at 184
(key 185); v17 unchanged (57 of 62); no other Reel finds a wipe. 29 keys: 587 of 801.

## Reconstruction of the hand keys (baseline 2026-11-25)

Each travel key rebuilt from its own reference (`python -m copycut_eval.reconstruction
--template templates/travel_vN.json --reference templates/videos/vN.mp4`), SSIM per frame vs
the original. Diagnostic, no threshold yet: it bounds what a user render can reach, and its
low stretches point at key errors. Known artefacts, not key errors: text the plate cannot erase
is drawn twice (v19, v25 titles); references with an irregular frame rate dip on fast motion
(v34, 30.0017 fps); a box that steps between held sizes is replayed box by box with its held mask (`split_held_boxes`); baked zoom, blur and smears are left out and not checked.

29 keys: mean of means 0.9880 (2026-11-29, text drawn without macOS font smoothing, see below; before it 0.9879; 2026-11-26: v30's missing flash at 337, found by the analyzer's flash sweep, 0.9846 -> 0.9854; v25's dog iris as a band-clipped circle and its THE/ART/OF headings measured, 0.9808 -> 0.9838; v26's opener rebuilt box by box with its held mask, an eval fix, 0.9805 -> 0.9902; v11's lyrics placed on their measured ink centres, 0.9831 -> 0.9838; v6's lyric words in the bundled Noto Serif Display Condensed fitted to the reference's ink width, 0.9671 -> 0.9780, then its missing TO, In and script Love and Fall's true end, 0.9786; v13's titles already match Georgia's proportions, kept; every Mac font now drawn by a bundled open stand-in, as on a render worker: v8/v11/v13/v15/v16/v31 within -0.0009..+0.0001; Himachal 0.9929 after refitting its title to Cabin, 0.994 with the Mac Gill Sans; `style.scaleY` stretches v6's lyrics and v14's BROOKLYN to the reference ink (letter overlap 0.27-0.37 -> 0.48-0.61; the rebuild cannot erase v6's lettering, so its SSIM barely moves), v6's portrait cut at 128 with its 2-frame grey negative and THE/MOON timing fixed, and v6 rebuilt by frame number: 0.9789; the check now keeps hand-written white silhouettes white and leaves clip fades out as already in the plate, and v13's fade follows the reference: v8/v13/v15/v18/v21/v33/v34 +0.003..+0.008; v13's ME and MOON fitted to the reference ink, 0.9738); 13 at >= 0.99, 15 at 0.98-0.99, 1 below 0.98 (after the font, smear, flash, title, strip and light-overlay fixes and the held-box rebuild; first run 0.9832).

Text without macOS font smoothing (2026-11-29, `FONT_SMOOTHING` in `engine/renderer/src/lib/textAnim.ts`):
all 29 keys and Himachal rebuilt with the thinner text and compared with the smoothed renders. No
key fell by more than 0.0001 (v29 0.9912 -> 0.9911, and main re-measured gives 0.9911 too), so no
title was refitted; the text-heavy keys rose (v8 0.9812 -> 0.9823, v13 0.9738 -> 0.9742, v6 0.9801
-> 0.9804, v11, v16, v27 +0.0003), Himachal stays 0.9929 (5th percentile 0.9844, worst 0.9623).
v10's row was stale: main already gave 0.9883, as it does now. The rebuild is deterministic (two
runs of the same code gave the same numbers for every key).

| Key | Mean | 5th percentile | Worst |
|---|---:|---:|---:|
| v13 | 0.9742 | 0.9590 | 0.7263 |
| v6 | 0.9804 | 0.9679 | 0.6437 |
| v34 | 0.9808 | 0.8759 | 0.4746 |
| v8 | 0.9823 | 0.9826 | 0.7769 |
| v14 | 0.9823 | 0.9568 | 0.6061 |
| v11 | 0.9837 | 0.9623 | 0.9608 |
| v22 | 0.9837 | 0.9697 | 0.9653 |
| v25 | 0.9838 | 0.9115 | 0.8322 |
| v32 | 0.9851 | 0.9420 | 0.9163 |
| v30 | 0.9861 | 0.9684 | 0.4246 |
| v9 | 0.9865 | 0.9808 | 0.7955 |
| v27 | 0.9871 | 0.9791 | 0.8212 |
| v19 | 0.9878 | 0.9196 | 0.9140 |
| v24 | 0.9882 | 0.9696 | 0.9490 |
| v10 | 0.9883 | 0.9796 | 0.5866 |
| v7 | 0.9892 | 0.9725 | 0.7061 |
| v33 | 0.9901 | 0.9831 | 0.4832 |
| v26 | 0.9902 | 0.9707 | 0.9544 |
| v15 | 0.9910 | 0.9595 | 0.8416 |
| v29 | 0.9911 | 0.9520 | 0.9519 |
| v17 | 0.9914 | 0.9773 | 0.9216 |
| v18 | 0.9919 | 0.9818 | 0.7899 |
| v16 | 0.9921 | 0.9758 | 0.9530 |
| v12 | 0.9923 | 0.9792 | 0.9328 |
| v23 | 0.9939 | 0.9913 | 0.9897 |
| v28 | 0.9940 | 0.9876 | 0.9874 |
| v31 | 0.9943 | 0.9884 | 0.9866 |
| v20 | 0.9949 | 0.9925 | 0.9863 |
| v21 | 0.9957 | 0.9830 | 0.9071 |

Key errors found this way: v19 and v25 titles are an extra-condensed face that every installed
font drew half again too wide. Fixed 2026-11-25 with the bundled League Gothic (owner-approved),
fitted to the reference's ink box on a render: v19 title frames 0.848 -> 0.921 (Reel 0.9817 ->
0.9876), v25 0.803 -> 0.900 (Reel 0.9732 -> 0.9808). v25's letters are also stretched 1.5x
vertically, beyond any font; matching that needs a text scale in the schema.

2026-12-10, "view kept across a cut", tried and not adopted. Short clips on the 29 keys are
mostly the analyzer's own: it finds 56 of the keys' 61 clips of 2-3 frames, but writes 73 more
that match nothing (40 an extra cut 2-3 frames after a real one, 12 a dissolve the key draws as
overlapping clips cut into fragments, 12 pops with no key box, 9 inside one key clip). Rule tried:
drop a cut when, one and two frames on, the view correlates >= 0.95 with the view one and two
frames before. On the whole-frame grid it broke a letterboxed synthetic test (the bars dominate
the correlation). On the footage-box grid the 29 keys went 592 / 877 -> 592 / 872 (v12's 38 lost,
v25 gained one), but Himachal lost 16 of 76 cuts: the box is the band's largest extent, so while
the band is narrow the grid is mostly black (177-199), and a strip changing beside unchanged
strips keeps the box correlated (16, 32). A per-frame band crop would fix the first, not the
second; not worth it for 5 boundaries.

2026-12-10, timing 2-3 frames off, looked at, nothing adopted. 58 key regions have an analyzer
region with the same box 2-3 frames off (mostly the end, 2 frames early). 27 of those sides are
an extra cut just before a real one that is also found (the short-clip fragments above); 37 are a
boundary in another place, about 31 cuts. Of those: ~15 are the keys' short overlaps (v30, v31,
v33, v9): the incoming clip starts on the analyzer's cut, the outgoing one runs on 2-3 frames
under it, but a dissolve fit on the luma grid shows the new shot already at 85-100% on the first
frame (v31 161-163, 188-190, 347-349), so the visible cut is where the analyzer puts it and the
extra frames follow a key convention, not the pixels. Real multi-frame dissolves: about 4 (v24
75-78, v33 49-51 and 112-115). The rest are transition frames the keys assign to one side or the
other: v25's glitch frames go to the outgoing clip (170), v18's smear onset to the outgoing clip
too (113). Rule tried offline: move each cut to the first frame already like the incoming shot
(within 2-3 frames, correlation 0.8-0.9 with the shot settled): 4-6 cuts move onto a key boundary,
28-66 correct ones move off it, because the keys cut on the first frame of new footage even when
it is blurred.

2026-12-10, research on the remaining misses (209 of 801), nothing adopted. By what the analyzer
has there: 113 start right and end wrong (58 end early on an extra cut inside the key clip, 31
end where the key draws an overlapping transition, 24 end late on a missed cut), 45 end right and
start wrong, 21 both ends wrong, 30 no analyzer region with the box (mostly v7's and v26's
panels). Of the 58 extra cuts, the key draws nothing at 26 (motion, speed ramps or key errors),
the next shot arriving 2-3 frames early over part of the picture at 15, and a track on the clip
(grade, invert, smear, clipProgress) at the rest. Close cut pairs (2-3 frames apart): 75 are both
real (v16, v17, v25, v28, v32 montages), 37 have one real cut, 13 none; the luma-grid signals
overlap fully. SigLIP 2 frame embeddings (approved model, offline on the pairs' frames): drop the
cut whose frame is >= 0.88 alike to the one before when the other cut is <= 0.75: 592 / 877 ->
594 / 867, tuned on the same keys, so not adopted. Learned shot detectors: TransNetV2 (above) and
AutoShot (CVPR-W 2023, built for short videos) both have MIT code but weights with no stated
terms (AutoShot's only on Baidu Pan) trained on platform videos without a licence, so neither can
be approved (root CLAUDE.md §10).

2026-12-10, analyzer target changed by the owner: visible cuts on the 29 travel keys, not whole
regions. Metric: distinct start frames (> 0) of every video region that is not a cut-out or matte,
key vs analyzer, `copycut_eval.cuts.score_cuts` with ±1 frame (the same rule as Himachal's
`cut_recall`). Baseline: 687 of 763 (recall 0.900), 157 extra of 844 (false rate 0.186). Target:
recall >= 0.95, false rate <= 0.10. Worst Reels: v12 6/14 (17 extra), v26 7/12, v24 10/16, v33
9/14, v18 23/32, v8 16/21 (20 extra), v7 22/28. `match_panels` stays as a diagnostic. Two suspected
key errors were checked and are real: v21 146 is a jump cut (same tripod view, a second figure),
v17 359 a cut in the side strips (the middle is black).

2026-12-11, tile reveals without drawn grid lines. The analyzer fits one picture switch per
cell and requires a seam on both axes while adjacent cells show different shots. Replaying
the new reveal pass over the saved 29-key analyzer outputs gave **689 of 763** matched
starts (90.30%), with **157 extras of 846** (18.56%). The baseline was 687 matches and
157 extras of 844. V9 gained one match and dropped one extra. In V8 the lower-left tile
first shows the next shot at frame 45, which scores as an extra against the key's frame 47.
A fresh V32 structural analyzer run emitted a 4-by-3 tile reveal at frame 186, when the
upper-right tile first shows the station. Fresh V8 and V9 structural runs reproduced the
scored changes. No candidates were found on the three separate test clips. Both travel
targets remain open.

2026-12-11, single-frame luma pulses. When the neighbouring pictures correlate at 0.95 or
higher, a candidate frame whose mean or luma tail moves 10 levels beyond both neighbours
can be a temporary brightness or grade change. Cuts in effect windows or followed by
another boundary on the next frame are kept. Replayed the rule on the captured cut-stage
inputs for all 29 references and reran the four affected structures (V12, V13, V18, V25).
The score remains **689 of 763** matches (90.30%). Extras fell from 157 to **151 of 840**
(17.98%, previously 18.56%). Both travel targets remain open.

A separate seam-strength replay would drop 15 unmatched panel starts. Frame inspection
showed that it would also erase actual effects, including V21's staggered rock reveal.
In V21 the four interior seams fall to 6–34% of their prior edge strength when the next
strip arrives, which supports treating the strips as one incoming shot.
A grouping rule needs to preserve the reveal's progress across those starts.

2026-12-11, joining columns that reveal one shot. The analyzer now groups a sweep when
each internal seam weakens as the adjoining column appears and the visible union remains
rectangular. V21's rock shot begins at frame 350 with mask steps at 357, 363, 369 and 376.
The merged mask covers the same reference pixels as the previous five masks on all 54
frames of their span. Replaying the grouping pass on the 29 saved timelines found the same
**689 of 763** matches (90.30%). Extras fell from 151 to **147 of 836** (17.58%,
previously 17.98%).

2026-12-24, cut-outs shown ahead of their cut (`preroll.py`, `[effects] preroll_*`). Fresh
structure-only runs of all 29 references: before **689 of 763** (90.30%), 148 extra of 837
(17.68%; one more extra than the replayed 147 of 2026-12-11); after **690 of 763** (90.43%),
**139 extra of 829** (16.77%). A subject of the next shot laid over the old picture two frames
early was cut where it appears; the cut now sits where the rest of the picture follows. Extra
cuts gone: v18 2 (now the key's 4, 23 -> 24 matched) and 38, v13's white silhouettes 129, 164
and 231, v15 30, v8 82, v14 335, v7 121; no Reel lost a match. Still there: v18 46 (key 48),
v13 31 (white for three frames, key 34), v8 18 (key 20). Himachal
unchanged (all thresholds met). Both travel targets remain open (need 725 matches and at most
about 80 extra).

Tried the same day and not adopted (offline, on a 160 px grey proxy of each reference):
- One general rule for staged reveals (walk back from a cut through the cells that already
  showed the new shot): finds v8's rectangles and v12's wipes but breaks strip layouts, where a
  neighbouring strip also "already shows" its picture: 689 -> 624 matches (v16 49 -> 39, v17
  59 -> 36).
- Dropping a pair of cuts when the picture before resumes after it: 9 extra pairs go, but so
  do keyed jump cuts (v6 60/65) and strobe edits (v25 6-16). Luma and edge likeness do not
  separate them: v6's keyed pair reads 0.92 / 0.98, its un-keyed pair 583/585 reads 0.95 / 0.98.
- Wider tolerance shows how much is timing: ±2 frames 701, ±3 706, ±5 712 matches. About 50
  key cuts have no analyzer cut within 5 frames.
- Frames checked by eye: v12's wipe at key 392 first shows at 395 (analyzer 396), so that key
  is 3 frames early; v26's extras at 33, 50 and 65 are one shot whose bars or box change; v22's
  62 and 80 are a foreground cut-out swapping over a held background; v27's 171/182 and 330 are
  a pole and a tree passing the lens.

