# studio/eval/

Benchmarks, fixtures and metric scripts. No component is "working" without a passing eval here.

```
copycut_eval/   metric implementations (cuts.py implemented; layout, text, transitions, matching TBD)
fixtures/        benchmark inputs — NOT committed if they contain media; see below
export/          Resolve/Premiere import fixtures and expected clip lists
THRESHOLDS.md    targets, set after the first baseline run
```

**Benchmark #1 — Himachal Reel (~22 s).** Answer key: `templates/himachal_v1.json`
(measured frame by frame against the reference; see `templates/CLAUDE.md` for how to read it).

**Media in fixtures.** Use only footage we own or have licensed. Never commit creators' clips or
music scraped from Instagram/Pinterest (CLAUDE.md §11). Large media lives in a private bucket;
`fixtures/*.manifest.json` lists object ids + checksums.

## Compound-rise diagnostics

Run the standalone evaluator from the repository root:

```sh
.venv/bin/python -m copycut_eval.reference_rises templates/videos/v24.mp4 templates/videos/v33.mp4
```

This opt-in diagnostic reads finished MP4s with FFmpeg; it does not use the
authored timeline, change a template, or enable effects in the app. It reports
30 fps proxy frames. V24 relief should give start/cut/settled frames 178/184/188;
the train lead at 325/331/335 is flagged without approving its weak motion fit.
V33 should give motion start 125, blend start 133, and settle 138.

These timings were checked against rendered experiments with replacement footage.
Neither an arbitrary moving edge nor a weak translation fit is sufficient to
generate a clean subject cutout. Keep the existing fallback when the fit is weak.

To preview a subject-first rise **after matching footage**, use the opt-in
desktop draft command. It needs pinned local Florence-2 and EdgeTAM weights,
the installed desktop renderer with local Chrome or Chromium, a full-frame
16:9 or 9:16 cut on a 30 fps timeline, and enough footage before the cut. The
replacement clip must match the timeline's aspect ratio. The source
may be 30 or 29.97 fps: the masks are computed from the renderer's actual
source frames, not from a separately timed FFmpeg decode. Pass
`--browser-executable` if Chrome isn't in its usual location.

```sh
.venv/bin/python -m copycut_eval.rise_draft --project build/match/project.json \
  --reference reference.mp4 --media build/match/public --out build/subject-rise-draft
```

The resulting `props.json` and `public` directory are ready for the local
renderer. `subject-rise.json` says whether the effect was applied or why the
original edit was preserved. When the mask step runs, it also records
`maskStatus` to distinguish cases like unavailable models, sampling failure,
ambiguous subjects and unstable masks. No files in the input project are modified.
This does not enable the effect on Android or in the API.

The reference inspector also reports experimental `localizedLeads` for a small
subject moving up over a nearly static background. It checks whether the
changed pixels actually match the incoming shot at shrinking vertical offsets.
The default draft does not consume these results. For a controlled local
preview, add `--localized-rise` to the desktop draft command. It requires
exactly one localized lead, all pre-cut frames tracked, an exact matched
full-frame cut, and reliable replacement masks. This preview reuses measured
upward offsets but fades the overlay out after the cut; it does not reconstruct
post-cut blur or automatically enable anything in the app.

To score a blind review, label each short test clip **before** running the
detector. Use zero-based frames on the 30 fps proxy: first visible foreground
motion, background cut, and first settled frame. Use `null` for a reviewed clip
with no rise. For example, `{"positive.mp4":{"firstVisible":25,"cut":32,"settled":38},"cut.mp4":null}`.

```sh
.venv/bin/python -m copycut_eval.reference_rises positive.mp4 cut.mp4 > build/rise-results.jsonl
.venv/bin/python -m copycut_eval.rise_blind_score labels.json build/rise-results.jsonl
```

The scorer checks only `localizedLeads`, reports signed timing errors, and
distinguishes misses, extra predictions, and false alarms. Exit codes: 0 for a
passing set with a positive, 1 for a failed check, and 2 for a negative-only set
or invalid input (see the verdict or error). A negative-only set is useful
evidence against false alarms, not a rollout gate. Keep synthetic and real
holdouts separate; a timing pass does not verify the replacement render.

### Publisher holdout: rise with flash, flicker, and background whip

The official [DaowiFX DaVinci Resolve preview](https://elements.envato.com/mask-transitions-for-davinci-resolve-drag-drop-4Z4Y43Z)
shows a foreground subject rising out of the bottom before the background whips
to the next shot. This is a publisher-edited stress case, not a sample of an
unadorned rise. Do not add the preview, excerpt, stills, or soundtrack to Git.

Using the publicly downloadable preview with SHA-256
`98f73d2739b3cea80f2a7b194eca783463761b6391b42a85cd4c3f1e41baa0b3`,
make a silent excerpt at 30 fps with
`fps=30,trim=start_frame=555:end_frame=620,setpts=PTS-STARTPTS,scale=640:360`.
The manually reviewed excerpt labels are first visible **23**, background whip
onset **31**, and first clean incoming background **37** (full preview frames
578/586/592 in the 30 fps proxy). Here the scorer's `cut` label is the first
background change, not the later hard switch to the clean incoming background.

The frozen diagnostic at `bdb5d5b` reported **no lead** on either the excerpt or
the untouched full preview. The localized path generated a cut candidate only
at the appearance flash (frame 23, mean RGB delta 0.186); the actual background
whip from frames 31–37 never exceeded 0.115 per frame. Lowering the hard-cut
threshold alone would not distinguish those events or account for the
foreground's freeze-frame flicker. Evaluate flash, foreground motion, and
background change separately before revising the detector. Once used to tune a
new approach, treat this case as development evidence, not its holdout.

The separate `python -m copycut_eval.whip_rises reference.mp4` diagnostic
checks centered tracks with brightness-independent patch matching and separates
the first matching subject frame, the background whip, and the first settled
frame. It reports **first matched**, not first visible: the earliest flashed
frames can be visible without enough recognizable subject pixels. This command
does not change either detector used by the desktop draft or app. The publisher
case was used during development; a new positive is needed for independent
validation.

For a labeled flash-and-whip review, run the frozen diagnostic before tuning
and score its JSONL with the same label format:

```sh
.venv/bin/python -m copycut_eval.whip_rises positive.mp4 control.mp4 > build/whip-results.jsonl
.venv/bin/python -m copycut_eval.rise_blind_score labels.json build/whip-results.jsonl --detector whip
```

The signed `firstVisible` error is the first **matched** frame minus the first
**visibly rising** frame in the labels, so it measures usable tracking lag.
The signed `cut` error compares the detected background change with labeled
whip onset. A repeat run on the publisher case above checks the scoring setup,
not independent accuracy.

### Independent review: smaller foreground rise over moving water

The publicly downloadable
[KTM300EXC Mask Object Transitions preview](https://elements.envato.com/mask-object-transitions-ae-5PFHDKY)
(SHA-256 `ed6dd8a4324e0e1c5910e7984a6e1b21dc7da4fe39182d24f973692695bd8310`)
is from a different author. In the 30 fps proxy, a monochrome woman rises a short
distance from the bottom while the surfer and water are still moving. The
background then smears vertically before the new shot clears. This is a harder,
related case: the opening cutout fades in and the outgoing plate is not static.
Manual labels before running the frozen detector: first visible **871**,
background change **885**, clean frame **889**. The excerpt is
`fps=30,trim=start_frame=840:end_frame=915,setpts=PTS-STARTPTS,scale=640:360`;
its labels are **31/45/49**. The gym-to-dancer excerpt (frames 630–699) is a
negative: the outlined dancer pops in rather than gradually rising.

The frozen detector at `7545671` emitted no leads on either excerpt or on the
full preview. Scoring reports a **miss** on the smaller rise and a **clear**
control. Treat this as a failed independent stress test, not as evidence for
activation. No detector thresholds or rendering defaults changed. The next
experiment should check whether motion compensation and shorter measured
subject travel can recover the rise without accepting the pop-in control.

Use `python -m copycut_eval.whip_rises --explain reference.mp4` to add
`whipChecks` to the report without changing `whipLeads`. Each check gives the
candidate settled frame, tentative background change, matched frame offsets
and the first rejection reason. On the moving-water excerpt, the right settled
frame (**49**) was found, but gradual water motion made the tentative background
change **41** instead of labeled **45**. The centered patch returned offsets
**38, 35, 36, 36, 37, 36** on frames 32–37, never approaching the settled
position. This is not a usable subject track. A close-up shows the subject
rises quickly near the start and holds before the wipe; it doesn't keep rising
until the background changes. A follow-on experiment should test localized
subject patches before the whip and distinguish a held subject from a pop-in;
loosening the travel check alone would accept the spurious patch.

A manual anchor can test whether the foreground motion itself is recoverable
without the background. Coordinates are `X Y W H` in a 320×180 grayscale
proxy at 30 fps. Pick the anchor on a frame where the foreground has already
risen but the old scene is still visible; end is exclusive.

```sh
.venv/bin/python -m copycut_eval.whip_patch surfer-to-woman.mp4 \
  --anchor 35 --box 155 54 24 25 --start 27 --end 42
.venv/bin/python -m copycut_eval.whip_patch gym-pop-control.mp4 \
  --anchor 34 --box 172 52 41 38 --start 25 --end 45
```

With those hand-picked subject boxes, the moving-water clip tracks two upward
steps on frames **31–33** (vertical offsets **31 → 5 → −5** relative to
frame 35) and then holds within about one pixel from frame 35 through 41. The
control reports no upward span; its cutout moves mostly sideways. Earlier,
very faint pixels in the rise are not a confident match. This is a
manual-anchor experiment, not a blind detection pass and not a render
approval. Neither automatic detector consumes it. The next accuracy gate is
selecting the foreground anchor and patch without a box or timestamp.

### Cut scoring for short montages

Cut scoring counts the **maximum** one-to-one matches within the frame
tolerance. With reference cuts at 10 and 11 and predictions at 9 and 10,
both predictions are valid at ±1 frame (9→10 and 10→11). Matching the
closest first would give frame 10 to the first reference cut, causing a
false miss and false alarm. The sorted earliest-compatible matching uses
each prediction once and does not alter the tolerance. Replaying the saved
Himachal and 29 travel structure snapshots returned the same match counts
as before; this is a scoring correction, not an analyzer recall improvement.

### Rapid cuts and one-frame flashes

Run the current analyzer, without changing its configuration, on two pairs of
local continuous shots (each source needs at least two seconds):

```sh
.venv/bin/python -m copycut_eval.rapid_cuts \
  --pair-a shot-a.mp4 shot-b.mp4 --pair-b shot-c.mp4 shot-d.mp4 \
  --out build/rapid-cut-review
```

Each pair yields five 60-frame, 30 fps portrait controls. Encoded frames must
decode pixel-for-pixel to the authored YUV frames before analysis. The manifest
records cuts and flashes separately; the trace distinguishes initial candidates,
settled cuts, and subsequent changes to the template's layer starts. Inspect
exact timing even when the normal ±1-frame score passes. Keep media in build.

Observed on December 20 with two pairs of local travel shots: both ordinary
cuts stayed at frame 30 and both isolated flashes became an effect, not a
cut. On both flash-at-cut fixtures, the effect stayed at 30 but the
whiteout-settling stage moved the structural cut to 31. On one three-frame
insert both exact boundaries survived. In the other, both 30 and 33 survived
candidate filtering and template assembly but disappeared during inset
classification. The template then held the outgoing shot instead of retaining
the insert. This is evidence about these controls, not the real-reel accuracy
gate or a replacement-render quality check.

### Cutout coverage after Android matching

Check the current catalog key against the JSON emitted by the profile-only
matching worker Android calls:

```sh
.venv/bin/python -m copycut_eval.matched_cutout_coverage \
  --template templates/travel_v33.json --project build/launch-cutout-match-check/v33/project.json
```

A cutout must still have its layer and a source backed by alpha or matte frames.
A named layer with no source does not count as reproduced; neither does a full
unmasked clip. Exit 1 indicates uncovered authored cutouts. Success establishes
asset binding only; it does not establish matte correctness, precise timing,
or handset/export parity.

On the December 20 local replay from 33 existing Japan gallery profiles,
Android's matching worker scored both V33 and V24 at 100% footage fit, filling
all 15 and 17 main slots respectively. Both passed the matching gate, but had
zero of two and zero of ten authored cutouts bound. The profile-only worker
has no source pixels for matte generation, and the current delivery worker does
not fill those layers. Continue with one selected cutout through the actual
export worker before claiming this effect family is preserved end to end.

Add `--piece-handles-ms 500` to check the existing Android upload ranges
without requesting extra media. The report compares each linked cutout's
source interval with the continuous source piece computed from used shots
plus the Android handle, clamped to that source. All 12 authored V33/V24
cutout intervals fit inside the current piece ranges in the 33-clip Japan
replay. This is a source-window check, not proof of a usable or accurately
sampled matte; no Android upload behavior changed.

### V33 silhouette with alternate footage

In the December 20 Japan-gallery replay, testing the actual V33 opening
silhouette frame on each candidate separated shot fit from subject fit. The
default pick and the first 14 distinct alternatives were rejected. Of 32
tested windows (one per eligible asset, including the default), eight passed
the existing offline Florence/SAM checks; omissions were 15 with no subject,
five too small, and four with the wrong shape. No thresholds changed.

The first accepted alternate retained the original V33 timeline and its
authored one-frame silhouette. Rendered side by side with the same replacement
clip and mask off, the eleven lossless frames 24–34 differed only at frame 27.
No frame in that window went fully black. Artifacts and per-window decisions
are in the ignored `build/launch-v33-alternates` directory. This establishes
that one authored effect can survive a better footage choice. It does not
enable retries on Android, verify the entire reel, or make 32 model calls per
slot a production recommendation.

### V33 person cutout shortlist (local evaluation only)

At the authored source frame, Apple Vision person rectangles were passed
through the existing crop/placement gates and ranked by distance from the
reference subject's on-screen width and height. Florence/SAM remained the
final gate. The default and first five stock alternatives were checked
against the first five shortlisted windows for each anchor.

| V33 anchor | Windows scanned | Stock: first five alternates | Shortlist: first five | Mac decode + shortlist |
| --- | ---: | ---: | ---: | ---: |
| `subject_27` | 32 | 0/5 | 5/5 | 4.0 s |
| `subject_353` | 31 | 0/5 | 5/5 | 2.9 s |

The first shortlisted window passed for both anchors; their default picks
failed. For the opening anchor, comparing against the complete earlier
baseline shows the planning gate promoted seven of eight accepted windows.
It missed one, so use the signal to rank rather than to permanently
discard windows. The known frame-27 rendered choice moved from 15th stock
alternate to 3rd shortlist candidate. These timings exclude final mask
checks, and both anchors use the same gallery. This measures technical
acceptance, not new rendered fidelity, handset speed, or Android parity.
The local scripts and reports are in ignored `build/launch-v33-shortlist`.
No app behavior or dependencies changed.

### V33 shortlist holdout: different gallery and matched export

The seven-clip temple/coast gallery shared zero source hashes with the Japan
study. Profile matching filled all 15 primary slots. The shortlist ranked the
only technically accepted opening cutout first; the default and other five
windows failed. At the closing cutout, all seven failed: five without a
subject, one wrong shape, and one rejected by the existing guard for a
person already appearing in the background. No fallback was forced.

The opening cutout survived piece rebasing, the delivery watermark and the
full 386-frame 1440×1080 render. In a lossless mask-on/off check, only frame
27 changed; the other six sampled frames were identical and none went black.
Visual review still found conspicuous holes around the head and raised arm:
correct timing and a technically accepted matte did not yield a clean
silhouette. Keep the shortlist off Android. Compare a mask-quality gate on
this failed visual example and the previously accepted Japan sample before
considering default use. Ignored local evidence: `build/launch-v33-holdout`.

### Silhouette quality probe

`copycut_eval.silhouette_quality.measure_silhouette` measures disconnected
foreground and small gaps in the upper part of a silhouette. It accepts
8-bit alpha normalized without stretching (384-pixel long side in this
replay). The gap metric scores the change after a small square closing on
a copy; it never fills any region in the real matte. The caller provides
any rejection limits; neither the renderer nor the matcher uses this probe.

An exploratory 4% upper-gap / 8% detached-foreground rule flagged two of
14 technically accepted V33 cutouts (24 frames). The second-gallery failure
scored 5.35% upper gaps; the previously reviewed Japan opening scored 2.49%
and passed. A separate Japan silhouette with a visibly fragmented shoulder
scored 11.60% detached foreground. Ordinary open arm space passed the
synthetic control. This small replay is not a false-rejection or coverage
estimate: validate against independently reviewed examples and different
poses before using it to choose footage. Local replay measurements are in
`build/launch-v33-mask-qc`.

### Silhouette probe on other template effects

The unchanged V33 limits flagged none of 40 frames across 11 already-bound
cutouts drawn from seven other templates. This includes 39 solid white
silhouette frames and one negative-effect control. Visual review showed the
V13 raised-arm opening and V15 bag/arm gaps passed, but the second frame of
V8's jeep-stop silhouette had visibly torn coverage around the raised arm
and still passed (1.81% upper gap, 0.55% disconnected). This is a false
negative, not evidence that the existing limits are ready to reject clips.

A diagnostic local-window variant measured 42.9% lost coverage in a small,
mostly occupied part of the V8 mask; the next largest frame in this replay
measured 16.8%. The variant uses a square about 30% of subject height and
requires at least 55% occupied area after closing. This was explored after
seeing the failure. Freeze its settings and check independent counterexamples,
including hands, carried objects, and natural openings, before promoting it.
No app behavior or thresholds changed. Ignored local evidence:
`build/launch-silhouette-holdout`.

The fixed local-gap measurement is now exposed by the same eval module;
callers must explicitly pass a `local_gap_limit` to include it in a decision.
In the 37-frame replay (18 assets), an exploratory 30% local limit caught
V8's torn arm (42.94%) and the fractured V33 shoulder (34.63%). The older
upper-gap measure was still needed for the V33 temple/coast failure (23.83%
local), and the clean Japan opening passed all three metrics. Eleven newly
scored V32 frames stayed below 30%, but visual review found visible gaps in
an intro subject and broken shoulder coverage in the outfit shot. The
combined rule is therefore an additional diagnostic, not a reliable general
rejection rule. Local replay: `build/launch-silhouette-frozen`.

### Short-lived mask loss between frames

In a local diagnostic, the neighboring alpha frames are translation-aligned
with the middle frame. A small erosion removes uncertain edges from the area
where both neighbors agree; the missing share measures how much of that area
vanishes in the middle frame. It does not fill or change any pixels. With
first and last frames explicitly unmeasured, 31 of 75 decoded frames across
28 assets had both neighbors.

| Reviewed frame | Missing agreed area | Visual finding |
| --- | ---: | --- |
| V32 intro, second frame | 4.29% | Transient torso holes |
| V18 `subject_199`, second frame | 2.21% | Transient shoulder/edge loss |
| V32 outfit, second frame | 1.21% | Existing shoulder gap worsens |
| V13 raised arm, second frame | 0.11% | Ordinary pose change |

The synthetic translating silhouette with a stable arm opening scored zero;
adding a one-frame hole triggered the diagnostic. The three visible cases
were the highest scores in this replay, but this is not an independent
threshold calibration. Persistent defects, the one-frame V33 flash, and
the last frame of the two-frame V8 mask cannot be fixed by this comparison.
Use it to select frames for a re-prompt experiment, not to automatically fill
missing pixels or to reject footage. Evidence: `build/launch-silhouette-temporal`.

### V32: verify visibility before repairing a mask

A lossless mask-on/off render confirmed the intro silhouette appears only on
frames 0, 2, 4 and 6. The biggest raw-mask dropout is on frame 1, an authored
invisible frame, so it does not need repair. The exact-frame box re-prompts
also failed to recover meaningful area there.

The outfit mask is visible on frames 170–172. Re-prompting its middle source
frame and accepting only additions inside the aligned neighbors' shared
interior reduced measured transient loss from 0.61% to 0.12%. A lossless
WebM round-trip confirmed no decoded color or neighboring alpha changes;
against an identically encoded control the final image changed only on
frame 171. Visual inspection still showed the persistent shoulder gaps and
stray white flecks on another person. The repair is too small to make this
clip suitable. Prefer a different source with a clear single subject rather
than applying this automatically. No product code or settings changed.
Local evidence: `build/launch-v32-reprompt`.

### V32 outfit: alternate source render

Compared one continuous window per distinct candidate in the existing
Japan gallery. The person/geometry shortlist found five technically viable
windows among 31 tested; only one of those five had a single prominent
person. Its garden-walk clip passed the existing offline Florence/SAM
checks. A mask-on/off lossless render using the same replacement changed
exactly frames 170–172, matching the authored flash; the neighboring four
frames were identical and no sampled frame went black.

The replacement removes the previous mask's stray white flecks and visible
shoulder holes. It is **not** a final fidelity pass: the full-body figure
ends at about 85% of the canvas on the pre-cut frame instead of reaching the
bottom like the authored outline, and looks suspended over the preceding
shot. Add a framing/grounding comparison before preferring even a clean
single-person clip. Android and default matching are unchanged. Local
evidence: `build/launch-v32-outfit-choices`.

### V32 outfit: shared crop check

With the same garden-walk footage and alpha, applied the same normalized
source crop (`x=.001, y=.11, w=.72, h=.72`) to the silhouette and its
continuing shot. The first visible silhouette now touches the bottom
of the frame rather than floating. Mask-on/off comparisons with the same
crop differed only on frames 170–172; frames 168–169 also matched the
uncropped render. The 35-frame continuing shot rendered without blackout
and the cutout visibly aligned with the person when the background changed.

This crop trades the floating appearance for a partially clipped foot
through much of the continuing shot and does not reproduce the original
pose. It is a framing experiment, not a launch-quality replacement or a
reason to apply the crop automatically. Product code, Android, defaults,
and the source gallery were unchanged. Review artifacts and per-frame
deltas are in `build/launch-v32-framing`.

### Android launch preview: V33 gradient and shipping path

The 30 top-level templates contain 41 gradient shape layers across seven
templates (V7, V12, V14, V22, V25, V27, V33). None match the current Kotlin
planner's `warm_flash_` ID gate. That planner is called by the debug render
activity, not by the shipping editor, so this is not evidence that the
shipping preview silently drops gradients.

On existing V33 replacement footage, rendered frames 100–115 with and
without only the `glow_102` layer in Remotion. Only authored frames 102–113
changed. At frame 108 the blue wash was visually obvious, with a mean
absolute RGB difference of 32.0/255. Local evidence is in
`build/launch-v33-glow-parity`.

The app editor requests the API preview unconditionally when adopting a
project. The API currently exposes that preview runner only for development
with a configured media folder. No production matched-project preview
is wired, and the server's replacement-footage export is a separate path.
The three preview API tests passed, including the documented 404 without
a preview configuration. Prioritize a real matched-project preview using
the same compositor as export, and keep gradient and timing cases as
acceptance checks. There is no production or Android change in this pass.

### V33 matched footage: half-size preview replay

Replayed the existing staged, rebased V33 replacement-footage delivery
fixture through the same Remotion composition at scale 0.5, H.264 CRF 22.
Compared 720×540 preview with the 1440×1080 export downscaled for comparison.
Both contain 386 frames at 30 fps (12.867 s). Preview was 4.79 MB versus
32.13 MB, but took 75.88 s locally with concurrency 3 and read the same
1.22 GB of local source pieces. This is a size and parity check, not an
upload or end-to-end latency benchmark. There was no audio in either file.

The frame-27 silhouette and the V33 glow matched visually in sampled
pairs. Mean luma SSIM was 0.970, worst 0.910 on frame 110 in the whip.
Existing silhouette defects remained. The label on the late transition
is a fixture artifact: the holdout setup stripped the other slot's
cutout marker while leaving it unfilled, causing the renderer's regular
template placeholder on both renders. Do not use these frames as launch
quality evidence. Local evidence: `build/launch-v33-worker-preview`.

Use the same compositor for preview and export, but do not simply send
the export-size pieces on every preview. Measure preview-sized used
source intervals next, retaining source aspect ratio, exact timing,
crop and mask coordinates. No app, server endpoint, or defaults changed.

### V33 preview: smaller source intervals

Re-encoded the seven existing rebased SDR source intervals to H.264 at
540 px short side without changing their aspect ratios, decoded frame
counts, per-frame presentation timestamps, or reported color tags.
Kept the same project recipe and original experimental alpha asset;
only each proxy's intrinsic dimensions changed in the render props.
Candidate video bytes fell from 1,215 MB to 35.5 MB (97.1% lower);
the unchanged alpha asset is not included in this count.

At the same 720×540 setting both previews have 386 frames at 30 fps,
with no timing shift in the sampled silhouette, blue glow, titles and
cuts. Mean Y SSIM was 0.965 (min 0.910 on whip frame 104). This preserves
the existing silhouette defects, not a fidelity sign-off. The proxy
render took 26.52 s vs. 75.88 s from original sources, but creating the
seven proxies serially took 49.67 s. The combined local time was about
the same; the principal measured gain is fewer video bytes, not quicker
first-time preview. No transfer, handset, HDR, audio, rotation, or VFR
verification was performed. The late placeholder is unchanged because
it is part of the existing local test fixture.

Evidence and scripts: `build/launch-v33-proxy-preview`. Test the real
Android intake/Media3 path and repeat preview reuse before choosing a
launch implementation. No app, worker defaults or export changes.

### V33 preview: when a smaller source clip can be reused

Android cannot reuse its existing analysis video as-is: the analysis
flow deletes the temporary 540 px proxy after upload and retains the
profile, not the video. The shipping export path still trims fresh
original-quality pieces; it must continue using originals.

Replayed real editor operations against the existing matched V33
fixture and checked whether each still fit the seven cached intervals.
Title, color, crop, a +100 ms slide, and a swap inside a cached range
reused all seven; a swap outside a cached range reused six and needed
one new interval. The coverage check also includes the used portions of
derived mattes' parent sources. The worker's existing rebase kept
absolute source times on each successful case. Local replay and
per-operation results: `build/launch-v33-preview-reuse`.

Prefer a short-lived preview-only cache on the phone, keyed by content
identity, proxy settings and actual timestamp coverage. Keep the original
start of a reused interval when rebasing onto it; a fit based only on
clip ID or project version is insufficient. Footage reuse does not mean
the old output can be shown after an edit, and a covered slide can still
invalidate a derived mask. Respect media removal, sign-out and storage
bounds; do not persist extra server copies. No cache, app change, or
handset timing measurement is shipped by this check.
