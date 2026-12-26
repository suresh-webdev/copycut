# Copycut travel editing handoff

Checkpoint: 23 November 2026. V21 foreground matching was committed through `e4cdb21`. See the V21 update below for the follow-up edit.

## What we are trying to achieve

Build a travel editor that analyzes a finished reference video, translates its editing decisions into reusable JSON, selects suitable clips from the user's own footage, and renders a finished edit. The reference supplies timing, shot roles, composition, transitions, masks, typography, and a grading target. The user's footage supplies the actual imagery. Study V6–V34 against hand-authored timelines, use the Japan trip library to test adaptation, and keep earlier templates as regression controls.

The user asked for 99.99% fidelity. Treat that as an open target. Report reference timing and geometry, visual reconstruction, and the quality of adaptation to user footage independently. A matching cut list alone cannot establish the overall score.

## What is working

- All 29 V6–V34 templates have hand-authored JSON and Python generators. A consolidated review contains 31 decoded exports covering 28 templates, including grading comparisons for V22 and V23. V28's eye macro remains unfilled because the Japan library lacked a usable shot.
- The recorded converter benchmark matched **410 of 801** region intervals and normalized geometries exactly. V10 recovered 26 of 26 panels. V17 recovered 14 independent row intervals and improved from 25 to 39 exact regions. V25 recovered all 23 opening shot starts and improved from 6 to 18 exact regions out of 40.
- Across seven Japan matching benchmarks, same-source lookalikes fell from **69 to 28**, with all 157 slots filled. Mean local fit also fell from 0.593 to 0.577. Continue checking both diversity and shot quality.
- The matcher can require visible details, prefer clean scenery behind person mattes, check that the subject remains in the same source shot through a transition, and reject clipped or incompatible foregrounds. These checks address bad V8 mattes, rooftop subjects floating over unrelated V12 terrain, and incorrect V24 object masks.
- V21's converter detects the first foreground hold at **3.567–4.400 s**. The fallback produced no extra detections on the other V6–V34 references or Himachal. Its inferred subject class still needs review. The latest Japan draft filled nine base slots and rendered two real mattes, including the carry at **7.900–8.300 s** and the white silhouette at **8.267–8.300 s**. The earlier held matte was rejected after a test generated a crowd-shaped foreground. The draft passed full decode and sampled-frame review.
- Latest checks passed lint, type checking, **634 Python tests**, **53 renderer tests**, and **12 guardrail tests**. Recent commits: `addb3a4` row recovery and object grounding, `a13b662` foreground hold detection, `621d1e9` continuous source handles, `e4cdb21` clipped foreground rejection.

## What still needs to be done

1. **Finish V21 mask-and-place.** Reproduce the five staggered plateau reveals at frames 146, 152, 156, 162, and 170 with individual silhouette flashes and independent held mattes. Keep the outer tent frame visible from frame 404 through the interior switch at 413. At frame 310, flash the background behind the traveler. The initial Japan draft showed a solid flash because that matte was omitted. The revised template uses a translucent flash that keeps the underlying shot visible. Validate the reference structure first, then use suitable user footage to confirm that the traveler stays grounded and fully framed.
2. **Close converter and renderer gaps.** Prioritize V17's diagonal and crossover reveals, V25's later cut timing and optical textures, and V22's thin title outline. Recheck earlier review feedback when changing shared effects. V2 needs a single visible clip with continuous same-source edge streaks and directional transitions. V4 needs early beat-aligned grid reveals and a place-led ending. V5 needs translucent video-filled text, center and star reveals, and three synchronized bands from one source that resolve into the full shot. Treat each as a behavior to verify against the reference and a decoded render.
3. **Improve editorial matching.** Group footage by scene, subject, shot scale, and story role before assignment. Detect near-duplicates across source files as well as repeated windows within one file. Give establishing shots, activities, details, and closers distinct jobs. Check actual crop, pose, setting, and continuity for main subjects. Use original user clips and surface missing footage when a role cannot be filled convincingly. Keep V1 out of the general user-footage edit list because it depends on purpose-shot matching plates.
4. **Verify music and grade in the finished render.** Measure audible beats or ticks against visible cut and reveal frames. Review opening, middle, and closing frames for continuity and framing. Compare graded and ungraded versions of identical shots, confirm the grade reads in motion, and watch for crushed shadows, clipped highlights, and skin-tone shifts.

## Latest V21 update

The previous render showed a flat white frame at 10.333 s when the foreground matte could not be made. The hand-authored JSON now keeps the one-frame cue at 60% opacity. This leaves a visible image whether or not the matcher supplies the matte. Exact reproduction of the reference's stronger background-only flash still needs a clean traveler matte. The revised project was generated by updating only the flash layer in the validated grounded Japan project, so the footage choices and timing are identical for comparison. The revised 536-frame render decoded cleanly. At frame 310, the 5th–95th percentile luma range changed from 250–250 to 155–239. Compare `preview.mp4` and `revised-flash.mp4` in the grounded Japan folder.

The following V21 pass measured the rock reveal boundaries and the tent opening from native reference frames. The renderer now applies held geometry and mask keys on the intended frame despite integer-millisecond rounding. V21's five rock strips begin at frames 350, 357, 363, 369, and 376. The rock view fits inside a measured fixed opening from frame 404 until the interior cut at 413. A dedicated moving tent-border plate remains open. The 536-frame `revised-tent.mp4` decoded cleanly. Frame 404 changed mostly at the sides, and frame 413 changed at the center. The renderer regression suite now has 54 passing tests.

The matcher now excludes fully transparent source regions from the duplicate-person and background checks. Hidden source regions can supply independently placed mattes without being mistaken for visible people or scenery. Visible regions still participate in both checks. This is a prerequisite for the staggered V21 plateau figures. The next step is to select and position five viable held subjects against one clean plate, then verify their cutouts in a local render.

## Where to resume

| Path | Purpose |
| --- | --- |
| `templates/videos/`, `templates/authoring/`, `templates/travel_v*.json` | Original references, hand-key generators, and generated timeline JSON |
| `studio/analyzer/src/copycut_analyzer/` | Reference converter, including foreground detection in `cutouts.py` |
| `engine/footage/src/copycut_footage/` | Candidate ranking, fit, and mask generation. Start with `selection.py`, `cutout_context.py`, and `cutout.py` for V21 |
| `packages/schema/python/src/copycut_schema/`, `engine/renderer/src/` | Timeline validation and rendering |
| `build/template-study/CONTINUATION.md`, `panel-fidelity.json` in the same directory | Detailed measurements, experiments, and local paths |
| `build/template-study/review/` | Consolidated local review folder |
| `build/template-study/v21/reference-mask-frames.jpg` | Native V21 reference frame study |
| `build/template-study/v21/grounded-japan/` | Latest V21 candidate project, media, and decoded preview |
| `build/japan-trip/import/videos/`, `build/profiles/` | 39 private Japan originals and reusable footage profiles |

### Working loop

Use `.venv/bin/python templates/authoring/travel_v21.py` to regenerate the V21 JSON after an authoring change. Use `.venv/bin/python -m copycut_footage.match --help` for matching options. Run `make render-project PROJECT=<project.json> MEDIA=<public-dir> OUT=<preview.mp4>` to render. Verify the export with `ffmpeg -nostdin -v error -xerror -i <preview.mp4> -f null -` and inspect reference-aligned frames before promoting it. Run `make check guardrails` before committing changes. Read `CLAUDE.md` and the repo's contribution instructions before editing.

Keep footage and renders local. Preserve original media and useful profile caches. Remove disposable renders and frame dumps as space is needed. Split reference analysis, converter work, and render review across agents where useful, with distinct edit scopes. Send progress about every ten minutes during long runs. Before a session ends, log completed work, verification results, remaining gaps, and the next useful action.

## Paused V21 plateau experiment

The unfinished code and template changes were removed at the user's request. The last completed matcher change is `3dabf31`. The Japan matching run was stopped before it produced a validated project or review render.

The following bounds were measured on the largest connected white silhouette at each onset in a 320 × 180 reference proxy. Coordinates are left, top, right, bottom, with the far edges exclusive.

| Onset frame | White frames | Subject bounds |
| --- | --- | --- |
| 146 | 1 | 254, 89, 261, 109 |
| 152 | 1 | 29, 102, 40, 119 |
| 156 | 2 | 232, 101, 247, 143 |
| 162 | 2 | 90, 108, 110, 160 |
| 170 | 1 | 129, 83, 216, 180 |

To resume, use five hidden source slots and held linked mattes over one consistent terrain plate. Use the actual alpha bounds to fit each subject into its placement box without stretching. Reject source-edge clipping and check setting and ground contact in the render. A prototype passed automated checks for alpha cropping but was never validated on the Japan output. Verify the white-to-natural switch and held poses through frame 191 before promoting a preview.

## Cut-outs on suitable subjects (24-25 November 2026)

Goal from the owner: effects made in After Effects or DaVinci (cut-outs, text behind a subject,
pop-outs, silhouettes) must land on a suitable person or object in the user's footage, never
"randomly". The approach that worked: the footage search, the cut-out planner and the cut itself
share ONE rule set (`engine/footage/cutout_context.py`, `matte.py`), and every claim is checked
on a real render against the reference, not on planner counts.

Rules now in place, in order of the commits: a person over a shot the reference filled with
people is kept; the subject must be there at the cut-out's own moment and of the shot's type; it
must be about as tall as the reference's (`cutout.subjectBox`, schema field added with approval,
46 hand-key boxes in `templates/authoring/subject_boxes.json`); person and background in settings
that suit each other; up to 3 subject boxes tried; never a person cut off by the frame; a
refused cut-out re-picks its shot (`[cutout] retries`); a subject in front of the title it should
cover (measured on the letters); props never a person and about the reference's shape; mattes
always hold their frames. `docs` for each live in `engine/footage/CLAUDE.md`.

Measured with the Japan library, real matching with segmentation: 40 of 56 cut-outs made across
the 15 templates that have them (71%; 37 of 46 without v24, whose food shots the library lacks).
Every one left out carries a plain note. By eye on v8, v18, v22, v26, v32: whole people at a
similar size in the reference's role; v22's title cover is real but weaker than the reference's.

Reconstruction baseline of all 29 hand keys (`studio/eval/THRESHOLDS.md`): mean SSIM 0.9832.
Key errors found and fixed: v24's whips now smear both sides of each cut. Open: v19 and v25
titles need an extra-condensed font (bundled open-licence font or a text width scale; both need
approval). Eval fixes: smears are baked into reference plates; plates cover every frame.

Next useful steps: decide the condensed-font route; denser footage descriptions (2 s apart now)
would let the search judge subject size before the cut; content matching stays off until a
human-picked footage set exists (it picked worse shots on v26).

## Fonts and key fixes (26 November 2026)

Every font family a template names is now bundled with the renderer (`engine/renderer/src/lib/
fonts.ts`, SIL OFL files from google/fonts, subset to Latin + punctuation + currency), registered
under the Mac family name so text sets the same on a render worker or phone (it fell back to Noto
Sans before). Metric twins: Arimo/Arial, Gelasio/Georgia, Tinos/Times New Roman, Cousine/Courier
New. Look-alikes scaled with `sizeAdjust`: Anton/Impact, Archivo Black/Arial Black, Archivo
Narrow/Arial Narrow, Pinyon Script/Snell Roundhand, Comic Neue Bold/Chalkboard SE, Cabin/Gill
Sans, PT Sans/Trebuchet MS, Kalam Bold/Marker Felt, Mulish/Avenir Next. Plus Noto Serif Display
Condensed for v6's lyrics, Orbitron for v23's shout and Oxanium for v23's lettering on the road. `fonts.test.ts` fails if a template names an unbundled family. The
owner gave standing approval to download open fonts as needed.

Key fixes this day: v30 flash, v25 iris and headings, v26 stepped box (eval), v11 lyric
positions, v6 lyrics (condensed serif, missing TO / In / script Love), Himachal title refitted to
Cabin. Key reconstruction mean 0.9864 with bundled fonts. Analyzer: white flashes per column third.

Next: the Android renderer does not have these fonts yet; a vertical text stretch (schema change,
needs approval) would close v6's big words (1.5-2.6x short) and v14's BROOKLYN.
