# Copycut quality benchmark and implementation plan

The product outcome is an export a beginner would post as-is. The replacement reel should deliver the reference's kind of experience with the user's own footage. Measure three things independently: technical integrity, faithful transfer of the edit, and how well the new reel works as a whole.

## Tools and where to use them

| Tool | Use in Copycut | Adoption |
|---|---|---|
| FFmpeg and ffprobe | Inspect the finished file for decode errors, missing streams, frame timing, near-black intervals, freezes, audio loudness and peaks. Use blur, blocking, and signal statistics to locate questionable segments. | Start here. The local build exposes these filters. Compare flags with the project timeline so an intentional dip or hold can pass review. [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html) |
| Netflix VMAF and existing SSIM | Compare aligned versions of the **same content**, such as a master and an encoded export or the same-reference reconstruction. Inspect low-scoring ranges along with averages. | Use as a renderer or encoding diagnostic. Reference scenery and independent user footage are different content, so they cannot be meaningfully ranked against one another with these scores. [Netflix VMAF documentation](https://github.com/Netflix/vmaf/blob/master/resource/doc/ffmpeg.md) |
| Google UVQ 1.5 | Optional no-reference video quality score, with per-frame scores for locating weak sections. Compare its ranking against known distortions and blind human judgments. | Best external model to pilot after FFmpeg. The upstream repository lists Apache-2.0 and provides inference and batch examples. Verify the exact checkpoint terms, local runtime, memory, and results on vertical travel footage before adopting it. [Google UVQ](https://github.com/google/uvq) |
| DOVER and PyIQA | DOVER reports technical and aesthetic video scores. PyIQA offers frame-level image scores that could help inspect visual quality. | Research references. DOVER lists noncommercial terms and PyIQA lists PolyForm Noncommercial and component-specific terms. Confirm rights for the exact code and weights before a product pilot. [DOVER license](https://github.com/VQAssessment/DOVER/blob/master/LICENSE) · [PyIQA license notes](https://github.com/chaofengc/IQA-PyTorch#-license) |
| Apple Vision aesthetics | An example of an image aesthetics API on a phone. It can inform what a frame-level diagnostic looks like. | Copycut currently targets Android. Keep evaluation in the studio until a measured benefit justifies a device integration. [Apple Vision request](https://developer.apple.com/documentation/vision/calculateimageaestheticsscoresrequest) |

A high quality score can coexist with the wrong shot or a pointless transition. Keep model scores as per-shot or per-export diagnostics and use the review rubric below to rank editorial outcomes.

## What we verified locally

On FFmpeg 9.0.1, the Bali control scan found a 0.20 s black interval at 3.267 s, a 0.833 s freeze beginning at 10.067 s, and integrated audio loudness of −7.9 LUFS. The freeze lines up with the empty slot in the project. The black interval needs editorial review because a correctly placed dip can be intentional. The loudness is a measurement and has no pass threshold yet.

A two-second, 360 × 640 VMAF smoke test scored 98.52 for the export compared with itself and 0.00 after adding a strong blur. These are checks that the local tool runs and responds to degradation. They are specific to the test and do not establish product thresholds. UVQ and the other model candidates have not been run locally.

Run the studio export scan from the repo root:

```sh
run=build/travel-benchmark/match/travel-cinematic-bali
.venv/bin/python -m copycut_eval.first_export \
  --pair build/travel-benchmark/analysis/travel-cinematic/template.json "$run/grade/project.json" \
  --render "$run/first-export.mp4" > "$run/export-quality.json"
```

The report stores timeline context with each finding. Decode failures exit with a nonzero status. Timeline gaps and possible placeholders stay visible for review.

## Implementation order

1. **Build repeatable test cases.** Use Travel Cinematic for the full reel, Forest and Italy for timing and sequencing, and Travel Masking for specific compositing effects. Use independent footage with suitable shots and a second ordinary camera roll with missing or weak shots. Store reference spans, fixture IDs, input checksums, project JSON, metric reports, and export paths. Keep media local. Start with the saved Travel Cinematic Bali control.
2. **Add export diagnostics to the studio evaluator.** Extend the first-export report with audio and video metadata and time ranges for black or frozen segments. Check flags against visible layers, expected fades, and intentional holds. Include a deliberate dip, an empty slot, a static hold, and a corrupted input in verification. Preserve raw measurements and classify findings with a reason.
3. **Annotate why the edit works.** Label a few meaningful moments across the opening, middle, and end. Capture the shot's role, timing, framing and movement, sound cues, effects, and grade. Use the [travel editing reference](travel-editing-reference.md) as the rubric. Mark uncertain intent as a hypothesis. Evaluate analyzer output against these annotations before using its labels to tune the matcher.
4. **Improve clip choice and sequence ranking.** Check whether a candidate can serve the moment, then compare complete sequences for progression, repetition, and pacing. When a mask or title needs a foreground object, verify its suitability and review the fallback on the second footage set. Compare grades on the same edit and same shots so grading is isolated from sequencing.
5. **Pilot UVQ alongside the existing measurements.** Pin the version and model, record runtime and memory, and compare against controlled blur, compression, freezes, and the existing clean exports. Check scenic holds, low-light shots, and stylized grades for false alarms. Keep UVQ optional until it contributes information beyond FFmpeg and the existing footage diagnostics.
6. **Use blind export comparisons before promoting a change.** Present the reference and randomized control/candidate exports made from the same independent footage. Ask which export carries the reference's feel and which is ready to post. Allow ties. Record reasons by time range and report results per template and footage set. Use distinct cases to tune and verify changes. Expand toward 25 travel references after the same improvement works on more than one style.

Only set a release threshold after collecting baseline and held-out results. Avoid combining visual quality, faithfulness, and post-worthiness into one number while disagreement between them is still informative.

### Review motion over an interval

Use still frames to locate defects such as broken mask edges, clipped text, and poor crops. Judge shot choice on the complete source interval and judge a cut with enough of the outgoing and incoming shots to understand both. Review connected groups of shots when movement, a sound cue, or a buildup only makes sense across several edits. Finally, watch the full reel. Use the same boundaries in the reference, control, and candidate when timing is preserved. When timing changes, align by editorial event and record the separate time ranges.

For Travel Cinematic, start with 0–5.3 s for the opening and destination payoff, 5.3–10.9 s for the middle sequence and empty-slot interval, and 10.9 s to the end for pacing and the closing hold. The 0.7-second cut previews in the existing footage evaluator are useful for quick cut inspection. Use longer review ranges when a beat or sequence extends beyond that window.

For a candidate that preserves timeline timing, add `--reference path/to/reference.mp4` for each `--render` to measure overlap between black and freeze intervals of the same type. Keep the overlap alongside the original timeline classification. It gives reviewers evidence to distinguish a reproduced dark pause from a new gap. Do not use identical timestamps for retimed sequences without aligning the editorial events first.

### Soundtrack timing and catalog availability

Run from the repo root:

```sh
.venv/bin/python -m copycut_eval.soundtrack_parity build/soundtrack-parity
```

The synthetic one-second project has a visual cut at frame 15 and three audible cues.
Preview and delivery settings both put the cues at 200, 500, and 800 ms; the middle cue
lands on the cut. A deliberate zero-offset control keeps the cut in place but puts
the first two cues at 400 and 700 ms and loses the third, so it fails the check.
This tests the local renderer after an audio asset is already staged, not Android or
the job upload flow.

In the Dec 21 checkout, none of the 30 top-level catalog templates references an audio
asset or has an adjacent M4A sidecar. Match-job sidecars, when present, inform matching
but are not attached as render media. So a successful visual recreation is not evidence
of a soundtrack-ready launch. Review which templates are intentionally silent; for the
others, use only rights-cleared tracks, bind them to specific catalog revisions in
server-owned storage, then rerun the offset check through match, preview, and export.
Keep designer cut timings fixed unless a separate editorial comparison approves changes.
No creator audio or generated media belongs in git.

The local pieces worker accepts explicit server-selected audio via `--soundtrack`. It stages
audio separately from the phone bundle, refuses tracks that do not cover the edit, and
keeps the original soundtrack offset. A two-shot clip-bundle test put all three synthetic
cues at the same times in export and preview, and all 30 export frames matched the silent
control. The API does not select tracks or pass this flag yet; no catalog audio was added.

For local API trials, set `COPYCUT_API_DEV_SOUNDTRACKS_DIR` to an operator-controlled folder.
Name each rights-cleared AAC/M4A file `<sha256-of-the-template-json-bytes>.m4a` and keep
registered files immutable so queued jobs and saved projects keep their selected track.
The matching worker checks the exact revision before using it. Only matches made with
this configuration carry the private track selection into both render jobs.
A new template revision requires a new explicit file assignment. No track is selected
by default, no files are bundled, and this does not enable a production queue.

#### V33 local API replay

A replay against the real development workers used V33's authored edit with a test-only
200 ms music offset, an existing replacement-footage profile bundle, nine matching pieces,
and a generated AAC track. All 15 authored primary shot intervals survived matching.
Both preview and export had 386 frames and the three cues at 500, 5000 and 12000 ms,
spanning the reel. The match, preview and export job folders were removed by the normal
API lifecycle. This is a timing test, not a mask-quality or Android device sign-off.
The tones and copied test template stayed local.

### First launch-catalog pass: one replacement gallery

Run the profile-only matcher against the top-level catalog and check gallery acceptance,
main-shot timing, and whether each authored cutout has a bound matte:

```sh
mkdir -p build/launch-catalog-triage
.venv/bin/python -m copycut_eval.catalog_triage \
  --profiles build/launch-cutout-match-check/profiles.zip \
  --gallery 'Japan travel fixture' --out build/launch-catalog-triage/japan.json
```

All 30 catalog definitions were valid and had reference vectors for this run. Twelve passed
this first screen: V9, V10, V11, V14, V16, V19, V23, V25, V27, V29, V31, and V34. Sixteen
had authored cutouts without bound mattes despite 100% primary fit. V20 and V28 failed
gallery acceptance (98% and 95% fit, respectively). No primary shot times shifted.

Start actual preview/export trials with V34 (11 main shots), then V19 (20) and V29 (21).
Repeat on a different gallery and review rendered clips on Android before signing off.
The 12 passing templates are candidates for that trial, not a release allowlist.
The target count of 34 is not reconciled by this run; it covers only the 30 catalog files.

**Independent gallery check.** A second run used the seven coast/temple clips from
the earlier holdout, with no clip digest shared with the 33-clip Japan fixture.
All 30 templates were checked again with reference vectors. The same 12 passed
the structural screen; the same 16 lacked cutout bindings and V20/V28 remained
blocked on gallery fit. No primary timing changed. This checks shortlist
stability across two inputs, not how varied or visually convincing the chosen
shots look. Next, render V34 from both galleries and compare the full reel before
treating its structural pass as evidence of visual readiness.

**V34 visual check: timing passes, shot selection does not.** The two matched
540px previews each rendered all 344 frames. All 11 shot intervals and four
intentional black breaks matched the reference, with no extra black segment
over 100 ms. The 11 shots drew from eight source clips in Japan and seven in
the coast/temple gallery, with no overlapping source ranges. That did not
prevent shots looking duplicated: in the coast/temple preview shots 5–6 are
the same beach composition and shots 7–8 are the same crowd scene. Japan
shots 7–8 also look like the same bamboo-path scene. The reference closes on
two waterfalls, whereas neither gallery produced a waterfall finale.
Both reported 100% fit. Keep V34 out of visual sign-off and inspect which
matcher decisions let a nearby view or a wrong ending subject count as a
good fit. Review contact sheets and report are local under
`build/launch-v34-visual`; no reference or replacement footage is committed.

**Why the V34 comparisons scored 100%.** A trace replay reproduced the exact
shot selections. The reference had 768-dimensional visual vectors, but none
of the 33 Japan or seven coast/temple profiles included visual vectors. The
matcher could not run its visual mismatch or repeated-view checks for those
choices. Both ending slots specify generic scenery with no required detail;
their observed scores ranged from 0.8435 to 0.9404 without visual evidence.
The audit now reports how many input profiles carry reference-compatible
vectors, separately from whether a template has reference vectors. The next
comparison needs compatible vectors on both sides before tuning thresholds or
concluding that the visual ranking does not work.

**V34, visual vectors restored.** On the same seven coast/temple clips, adding
only their cached 768-dimensional vectors changed 10 of 11 assignments.
Adjacent same-source pairs fell from two to zero and all 344 frames and four
black breaks held. It did not restore the waterfall ending: the two closer
shots now show a green ridge and a built-up terrace. Their visual similarities
were 0.773 and 0.680, above the generic 0.56 mismatch floor. The matcher called
only three shots good and eight usable, but the coverage score still returned
100%; usable warnings do not count against that score. The audit now lists
weak main shots separately. Do not raise the generic threshold on this one
gallery: first test an explicit ending-subject requirement against both
galleries without waterfalls and a positive gallery with matching footage.

**Draft waterfall requirement.** Using the existing required-detail filter
on the last two slots, each V34 negative gallery correctly left both slots
unfilled (81% fit and not eligible, versus 100% before). Adding one locally
cached profile with waterfall captions filled the first slot in each gallery,
but not the second. That is a positive control for the filter, not a visually
reviewed full positive render. The catalog definition remains unchanged until
a gallery with two suitable shots and actual visual review passes. Missing
footage guidance now names the required detail instead of requesting generic
scenery. Draft and replay output: `build/launch-v34-detail-gate`.

**V29 visual check: timing passes, subject selection does not.** Both local
replacement galleries produced 229-frame previews with the 21 authored
video-region intervals intact, no overlapping source ranges, and the same
measured 2.033-second dark opening as the reference. At 3.6 seconds the split
layout remained, but neither preview showed the authored bird or road vehicle.
Both also replaced the separate bird and dog details with unrelated footage,
despite 100% fit. The coast/temple run used compatible 768d vectors and still
marked 14 of 21 regions usable rather than good.

A draft requiring the corresponding bird or dog detail in the four animal
slots rejected both galleries (80% fit, four unfilled regions). This is
negative evidence only. Keep the catalog unchanged until suitable animal
footage passes the positive check and the full split sequence is reviewed.
Local previews, still comparisons, and draft report: `build/launch-v29-visual`.

**V19 visual check: the headlamp transition needs both a better clip and
renderer parity.** The Japan gallery scored 100% without visual vectors.
Its local preview kept all 414 frames, the 20 authored shot intervals, and
the reference's 400 ms dark bridge at 9.533 s. But the headlamp trail began
over a seated crowd instead of headlights, and its angle/placement during
the bridge differed from the reference at frames 288 and 293. The two
pool shots at 4.75 s and 6.48 s had no swimmers. The visual-vector-enriched
coast/temple gallery was rejected at 75% and was not rendered.

The Android native render plan supports the special warm-flash gradient
shapes, not V19's animated polygon `headlamp_trail`; it lists that layer
as not drawn. This is a separate renderer limitation from choosing the
wrong starting shot. Do not sign off V19 from desktop timing alone.
Local comparisons and frame contact sheet: `build/launch-v19-visual`.

The native renderer now handles solid polygon clipping with the transform,
opacity, and screen blend used by the V19 light trail. The Android JVM
regression checks frames 284–297, paint order, opacity, and rotation about
the box center, and unsupported blends remain listed as not drawn. The debug
build succeeds. A phone render and the wrong-footage fix are still needed
before V19 can pass.

The required-detail matcher no longer borrows captions across source cuts
when a short window has no sample of its own. A V19 regression places a
headlight caption before a cut and checks that only that source shot can
satisfy the headlight requirement. Using the requirement in a V19 draft,
the 100%-fit Japan gallery instead leaves the headlight shot empty and is
correctly rejected at 95%; the coast/temple gallery remains rejected at 75%.
Both now ask for a vehicle shot showing its headlights. This experiment
had no real positive headlight clip, so only the common matching fix is
committed; the V19 catalog definition is unchanged.

The synthetic V19 phone fixture is reproducible without any gallery media:
`.venv/bin/python apps/android/tools/light_trail_fixture.py generate build/launch-v19-android-parity`.
It writes the authored polygon on a solid background at 1440×1080. Render the
generated `project.json` with the existing debug RenderActivity fixture flow
(documented in `apps/android/CLAUDE.md`), then run the same script's
`check REFERENCE CANDIDATE` with the generated `reference.mp4` and Android's
`out.mp4`. The desktop control and its re-encode pass; missing, shifted by
one frame, mirrored, and normal-blended trails are rejected. This validates
the checker, not Android output; no phone or emulator was used in this pass.

The Android editor now shows a notice when a matched project contains
unfilled subject cutouts, before the user previews or exports. The saved
100%-fit V24 and V33 matches would report ten and two missing cutouts,
respectively. This does not generate masks or block export. Android
unit tests and the debug build pass; device UI verification is pending.

A synthetic API run confirmed a separate cutout delivery limit. Both piece
routes rendered 58 frames without a bound mask and cleaned their job folders
on DELETE. A direct local render with the PNG mask also rendered 58 frames.
But a project referencing that mask failed on both piece routes because
the clip-only upload had no mask frames. Android now explains this before
preparing or uploading clips rather than retrying or silently removing the
effect. Unbound or unused cutouts don't block this path. Transport or
server-side generation of masks is still needed. No production retention
or delivery behavior was verified in this local check.

Matte planning now keeps the original colour interval even when the cutout
is the source clip's only use. The renderer refuses an uploaded interval
that starts after the matte origin or ends before its required colour
frames. A locally staged cutout with valid coverage matched all 58 decoded
frames of the previous render; shifting the matte origin 33 ms before the
uploaded piece was rejected. The phone still does not upload mask files.
