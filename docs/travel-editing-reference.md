# Travel editing reference

This is Copycut's shared record of editorial judgments. Use it when triaging a benchmark failure or proposing a change to the analyzer, matcher, grading, or renderer. The first-export test uses independent footage and asks whether a beginner would post the result as-is.

## Reference judgments

| Reference | What to learn from it |
|---|---|
| [Travel Cinematic](https://www.capcut.com/template-detail/TRAVEL-CINEMATIC/7565974918446255365) | The whole-reel benchmark. A close-up and blink-like transition set up a destination reveal. Changes in pace and a coherent grade make the shots feel like a trip. |
| [Travel Masking](https://www.capcut.com/template-detail/Travel-Masking/7562165854410919221) | Animated masks, multiple panels, and overlapping shots. The owner found the technique useful and the overall sequence less compelling. Use it to test individual effects. |
| [2 Weeks in Italy](https://commons.wikimedia.org/wiki/File:2_Weeks_In_Italy_-_A_Cinematic_Travel_Film.webm) and [Adventure in Europa](https://commons.wikimedia.org/wiki/File:Adventure_in_Europa.webm) | Color consistency, rotation between different kinds of shots, and how one clip leads into another. |
| [Forest](https://www.capcut.com/template-detail/Cinematic-Travel/7486357851779157301) and [Ryan Yuen's hike](https://www.ryanyuen.co.uk/content) | Simple introductions, purposeful timing, and progression. The hike has a readable arrival, preparation, ascent, and payoff. |

Keep AMV examples separate when comparing results. For travel, judge a cut by how it serves the journey, the destination, or the experience of the people in the footage.

## Preserve the editorial purpose

The replacement footage can feature a different destination, subject, or activity. Judge whether it preserves the function of each important moment in the reference and tells a coherent story of its own. A close detail of a boat can set up a wide coastal reveal if the two shots make a readable pair. Review the setup and payoff together in the rendered sequence.

Use a mask when the replacement shot has a foreground object that supports the reveal. If that shot is unavailable, first consider another suitable shot. Then evaluate an alternate reveal or a clean cut on whether it preserves the same intent. Apply the same judgment to grading. The palette should connect the new shots while keeping intentional changes in light or mood.

Judge the whole export from opening to ending before passing it. Check that every major effect has a purpose, each cut advances the sequence, and the grade supports the footage. A technically correct transition can still fail this review if it distracts from the trip or interrupts the payoff.

## Turn each observation into a transfer test

Record the reference and time range, what the editor appears to be doing, the footage the effect requires, and what the exported video must show. Treat inferred intent as a hypothesis. Add the result after inspecting the replacement export.

| Intent | Footage and effect to test | Evidence on the export |
|---|---|---|
| Pull the viewer into a place | A readable setup and a destination shot that pays it off | The viewer can follow the setup and reveal even when the person and destination change. |
| Reveal a title from behind a landmark | A replacement shot with a foreground silhouette and room for the letters | The object covers the correct parts of the title until the reveal. The text becomes readable at the intended time. Edges stay stable. Also run a footage set without a suitable object and review the fallback. |
| Make the edits feel like a trip | A set of shots that establish a place, show activity, and give the sequence a payoff | The sequence progresses. Close-ups, motion, and wide views each contribute something. Meaningful shots hold long enough to register. |
| Keep the trip visually coherent | Shots from several lighting conditions | Adjacent shots feel related and intentional shifts such as daylight to sunset remain visible. |

Review the full reference before choosing which moments to annotate. Include simple moments that work through timing and shot choice, alongside effects that require compositing.

| Aspect | What to compare across the reference and replacement edit |
|---|---|
| Story and shot order | What each section contributes, how the place or activity develops, and whether the ending resolves the opening. |
| Choice of moment and pacing | The action within each selected interval, frame of the cut, length of the hold, and how the pace changes. |
| Framing and movement | Where the viewer looks before and after the cut, shot scale, subject placement, and whether motion carries across the cut or deliberately changes. |
| Sound and picture | How music, accents, pauses, or ambient sound support specific moments. Check beats in the export when they matter to the edit. |
| Layered effects and type | Whether masks, titles, transitions, or panels have a purpose and can be carried by the replacement footage. Check timing, legibility, and stable edges. |
| Grade | Whether exposure and color connect the shots and preserve changes in light or mood. |

For a failed moment, identify where it broke. The analyzer may have missed the effect, the matcher may have chosen footage that cannot support it, or the renderer may have produced an unstable result. Record the finding with the footage set and export so the next change can be checked against it.

## First transfer result

Travel Cinematic on the seven Bali clips produced a 17.4-second vertical export. The matcher filled 19 of 20 regions, with six good picks and 13 weak picks. It drew the filled regions from three input clips. Frame review showed the same beach and aerial views recurring, a visible gap where a slot was empty, and false text from the reference watermark. The opening moved quickly through scenery without reproducing a readable close-up setup. This result falls short of the first-export bar. Use it as the control for changes to shot-role matching, source variety, and watermark rejection.

The landmark title example still needs a dedicated reference and independent footage test.

### Diagnosis of the Bali control

- The opening close-person slot (`clip_006`, 0.833–3.267 s) uses a wide terrace view. Slot labels and embedding similarity let an unsuitable setup through. Audit candidate rejection at the opening before changing whole-reel weights.
- The current boundary detector pairs only layers with exactly equal end and start times. It produced 12 links across 19 consecutive primary region starts. Seven went unpaired, including the 200 ms gap immediately after the opening setup and two overlaps. Review these against the reference so intentional dips and layered overlaps get the right kind of link.
- The 19 filled slots use three of the seven input files. Inspect which candidates were rejected by subject, crop, motion, or neighboring-shot constraints before tuning reuse. Review shot variety together with continuity.
- `clip_014` stays empty. The matcher requests a wide pan with a person, and the export shows the empty slot. Compare a suitable alternate and a deliberate fallback in the same template before changing the behavior of missing slots.
- The analyzer produced ten text layers, including the CapCut mark and fragments of it. Review whether each text layer belongs to the story before treating it as a required edit.
- The run contains no linked cutout and cannot establish whether Copycut can transfer a title-behind-object effect. Use a dedicated positive and negative footage pair for that test.

Use the opening as one diagnosed failure. Keep the existing Bali render as the control and also review representative holds, ordinary cuts, text moments, and the ending. Prioritize fixes that help more than one moment or reference family.

### First iteration on Travel Cinematic

A frame-by-frame check around 3.2–3.8 s shows the eye closing into a warm film-burn overlay as the waterfall appears. The Bali control shows black frames and false OCR during this span. The visible failure includes the transition itself, besides the selected setup shot.

The reviewed-template experiment removed detected text without changing the timing or embeddings. The matcher still used three source clips and left one slot empty. A second experiment kept the visual-interest signal in the score and removed its hard cutoff for this run. All seven Bali sources then reached assignment and appeared in the sequence. Both reviewed-template runs had two good picks, 17 weak picks, and one empty slot. Turning off the framing or basic quality gate individually did not admit the four excluded sources. These results establish that source variety is constrained by the generic visual-interest threshold on this footage set. Review the alternate exports before changing the default.

The rendered seven-source experiment introduced temple, farming, and ceremony footage. The opening still used a wide terrace shot for the close-up, the film-burn span remained black, and the 10.067–10.900 s freeze persisted. A separate beam-ranking trial that prioritized filled slots produced the same 19 selections and the same empty slot. Keep both changes experimental. The three sequence previews in the local benchmark show the reference on the left, the reviewed-template control in the middle, and the broader-source experiment on the right.

A narrower matching change let footage with a detectable person at a plausible scale compete for a tight person slot, even when its generic interest score was low. With the reviewed Bali template, only one slot changed. The 0.833–3.267 s opening hold moved from wide terraces to a portrait crop of a ceremony. It better preserves the change in shot scale, but the selected view is from behind and does not recreate the intimacy of the eye close-up. The film-burn gap and empty slot are unchanged. The side-by-side opening export is saved under `build/travel-benchmark/match/travel-cinematic-bali-role-candidate/`.

### Forest with independent Bali footage

The first Forest export retains the main title and the long scenic holds. It repeatedly moves between the same beach and terrace shots, so the original progression from road to walk to water and fern detail is lost. The early empty region and several OCR fragments are visible. The technical scan reports a 0.967 s black and frozen interval at 1.233–2.200 s. The reference also darkens there, so review it separately from the earlier 0.133 s empty video region. The default freeze threshold is 0.5 s and does not catch that short placeholder.

Of 19 detected cutout layers, 13 had no anchor in the template, five linked effects were omitted after footage checks, and one generated a matte. Keep the comparison as a baseline. Rendering a matte only proves that the effect is present. Review its role and timing before treating it as a successful transfer.

The analyzer now filters explicit CapCut text in the preview branding corners. Applying the filter to saved detections rejects four Forest layers and two Travel Cinematic layers while preserving Forest's central titles. Garbled OCR still needs a separate check. The matcher also clears stale missing-footage warnings for materialized cutouts.

### Forest sequence comparison

Review Forest in groups. The first 5.2 s move from a fast preview to the title over the road. From 5.2–13.3 s, the film establishes the forest and moves into a walk and vegetation. From 13.3–19.3 s, road, lake, and moving water change the pace. From 19.3 s to the end, the fern supplies a quiet detail. For the Bali footage, review whether each group contributes comparable progression with the material available.

In a four-way assignment experiment, the Forest variant with visual interest left in the score, its hard cutoff disabled, and twice the source-reuse penalty filled all 24 main regions and used all seven assets. The control filled 23 and used three. The variant had six good picks versus nine in the control. On the same 19 measurable cuts, the mean visual-relation error fell from 0.126 to 0.090. It also generated zero cutouts versus one in the control. On Travel Cinematic the same policy still had two good picks, 17 weak picks, and one empty region. Keep the policy experimental and compare the actual exports.

Use `copycut_footage.match --config <toml>` to rerun with a saved matcher configuration. The local candidate config is `build/travel-benchmark/config/sequence-candidate.toml`. It sets `min_interest = 0.0` and `penalty_asset_share = 1.0` against the current defaults of 0.48 and 0.5. Both Forest exports use the same grading code and settings. Different selected footage changed the automatic grade, so this comparison cannot isolate the visual effect of grading.

The Forest sequence candidate rendered with no unfilled primary region. Adjacent shot groups now include farming, aerial terraces, village rooftops, coastline and ceremony imagery. The candidate closes on a local detail instead of another long terrace view. The 1.233–2.200 s dark interval and the old OCR text still appear because both comparison exports use the same saved analyzer input. Review the side-by-side in `build/travel-benchmark/match/forest-bali-sequence-candidate/comparison.mp4` (reference, control, candidate left to right).

### Continuity fallback for an empty slot

A narrower attempt to add one extra source per asset in candidate-poor slots did not improve Forest or fill Travel Cinematic's missing region. The matcher now tries a different fallback after assignment. For adjacent or overlapping full-frame regions with compatible geometry, it can map the empty region to the previous source's continuous time interval. The source must have enough material in the same detected shot. Slots with linked cutouts or effects that would alter this handoff are kept out of this fallback. The project records an adaptation and leaves the rest of the timeline timing intact.

Travel Cinematic on Bali went from 19 to 20 filled primary slots. The 10.067–10.900 s placeholder freeze disappeared from the exported-video scan. The 3.267–3.467 s black film-burn gap remains. The comparison is saved under `build/travel-benchmark/match/travel-cinematic-bali-role-candidate/continuation-comparison.mp4`.

Forest's 0.167–0.300 s placeholder was filled by continuing the previous shot, with all 24 main regions present in the resulting export. Its separate 1.233–2.200 s dark interval remains. On the three vertical street and scooter clips, the same-build Travel Cinematic control had eight empty regions. The fallback filled three, leaving five. This improves coverage when source handles exist and still leaves gaps when available footage cannot carry the edit.

### Compare dark pauses with the reference

The aligned reference scan shows that Forest's 0.967 s black interval is fully covered by the reference's own dark pause. Preserve that pause before the title. Only 66 ms of Travel Cinematic's 200 ms exported black interval overlaps black in its reference. The source changes from darkness into a warm film burn before the destination shot appears.

A Travel Cinematic trial used 333 ms of continuous incoming footage and a warm gradient pulse. The rendered export had all 20 primary slots filled and no black or freeze events at the configured scan thresholds. It gives the cut a warm light cue and a clean handoff to the beach. It is a hand-authored approximation. The analyzer has yet to recover the moving burn pattern automatically. Compare the reference, continuation control, and trial in `build/travel-benchmark/match/travel-cinematic-bali-continuation/warm-transition-comparison.mp4`.

Automatic warm-flash detection now looks for a brief warm brightness peak and recovery across frames at a dark gap. Core analysis found one layer at 3.267–3.667 s in Travel Cinematic and none in Forest. Transferring only that generated layer onto the saved Bali project removed the scan's full-frame black event, and the scan reported no freezes. Review showed a flat gradient covering the footage gap before the incoming shot appears. It lacks the moving texture and footage visible under the hand-authored trial. Android currently skips shape layers, so this result is verified only for the desktop render.

The matcher can now extend a compatible incoming full-frame shot under an automatically detected flash. It requires an unused source handle in the same detected shot, keeps the existing end time, and leaves the opaque fallback in place when there is no suitable handle. Bali gained 200 ms of incoming surf footage under the flash. The softer peak keeps the subject visible through the effect, and the final scan reported all 20 main regions filled with no black or freeze events. The three-clip vertical set also supported the flash but still had five unrelated empty slots. The softer desktop export is at `build/travel-benchmark/match/travel-cinematic-bali-flash-soft-peak/first-export.mp4`. The Android renderer still needs the overlay.

Android now renders the generated full-frame warm flash in its debug and app MP4 export compositor. A one-second surf fixture verified gradient direction, blend and decay on the emulator. The full 17.4 s Bali export also completed at 1080 × 1920, with 20 main regions and no black or freeze events at the scan thresholds. The first phone run exposed three video-opacity tracks that previously went unsupported. The Android compositor now samples those tracks with the same easing as desktop. This support is specific to generated warm flashes and video opacity. Text, cutouts and other shape styles still have separate rendering limitations.

With Android video opacity enabled, the same full Bali render completed on the emulator with zero unsupported layers reported for that project. Two aligned fade windows moved much closer to desktop (SSIM 0.829 → 0.976 and 0.871 → 0.989). The third stayed at 0.988 because the same footage was already underneath the fade. No black or freeze events were detected at the configured thresholds. The Android export is `build/travel-benchmark/android-flash-check/bali-android-with-fades.mp4`. These measurements validate renderer behavior for the selected timeline. They do not establish that the edit recreates the reference's story or is ready to post.

## Footage bins and timing checks

The travel review exposed three selection failures that a good per-clip similarity score could hide. A foreground torso could survive even when its head was already out of the source frame, texture-only water could fill a visible beat, and nearby takes could dominate the available choices for a split screen. Adobe's travel workflow sorts footage into bins and pulls selects before cutting. Copycut now groups sampled intervals by what they can contribute and keeps a spread of scene and role combinations in the shortlist. Place shots establish the destination, people and action cover the experience, and details support it. Transit and texture carry less weight, especially when the footage already contains suitable coverage. [Adobe’s travel footage workflow](https://www.adobe.com/learn/premiere-pro/web/import-and-organize-travel-footage)

A nearby beat can move a plain shared cut by up to two frames before selection. The matcher protects section boundaries, fast montage, and layered edits such as reveals and cut-outs. It uses soundtrack accents to judge motion inside the resulting windows. This lets a scenic hold span more than one beat when the surrounding cuts and musical phrasing support it. [BEAT research paper](https://arxiv.org/abs/2605.27067)

The matching path calculates correction and the creative look from the selected SDR profile intervals. Review the paired source and graded frames when the effect is hard to judge from the edited sequence alone. [DaVinci Resolve’s shot matching workflow](https://www.blackmagicdesign.com/se/products/davinciresolve/color)

### V2 edge streaks and whip cuts

Review both a held shot and a cut. A held shot should show horizontal streaks along both edges, feathered into a clear center. Each streak uses the current frame. At selected cuts, the whole picture briefly smears along the measured axis. Titles stay legible above the footage.

Remotion renders these as the `edgeStreak`, `motionSmear`, and `smearAngle` tracks. The analyzer applies the measured timing to the bundled V2 reference. Automatic recognition on new references and native Android rendering of these tracks remain open.
