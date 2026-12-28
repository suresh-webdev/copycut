# Quality checklist: built-in templates on replacement footage

The persistent status list for v1 (owner brief, 2026-12-25): users pick a built-in template and
supply their own videos; they do not upload references. A template is done when its defining
edits are recreated on several suitable galleries, clips are matched reliably and the Android
export looks right. Passing tests is not evidence of that.

Update this file whenever a status changes. Evidence lives in `build/` (git-ignored, local);
longer write-ups are in `docs/copycut-quality-benchmark.md` and `studio/eval/THRESHOLDS.md`.

## How to read the status

- **Screen**: `copycut_eval.catalog_triage` on a gallery's profiles (fit, shot timing, cut-outs
  bound). Structural only: it does not look at a picture.
- **Seen**: a rendered preview was compared with the reference by eye.
- **Device**: rendered on an Android phone or emulator. Emulator runs are listed near the end;
  nothing has run on a real phone.

Reproduce the screen (37 s, no models):

```sh
.venv/bin/python -m copycut_eval.catalog_triage \
  --profiles build/launch-cutout-match-check/profiles.zip \
  --gallery 'Japan travel fixture' --out build/launch-catalog-triage/japan.json
```

## Catalog: 30 definitions, 34 intended

`templates/` holds `himachal_v1` and `travel_v6` to `travel_v34`. The references `v2.mp4` to
`v5.mp4` have analyzer output in `build/analyze_v2..v5` but no hand-made, verified template, so
they are not in the catalog (root `CLAUDE.md` rule 4: templates are hand-verified first).
Open task: author and verify v2 to v5, or confirm the launch catalog is 30.

## App flow (owner, 2026-12-27)

The owner's words: "we go inside and then we allow them to view existing user created vidioea
dn anew video option and then , when lcikc they can select tempalte first adn then user videos
and then we analyse and say how well it suits, or give an auto select button we picks vidoe
from gallery a suitbale ones for that template and ten give the final edited vidoe with an
video editor like inshot whey they acn edit their user made template video adn then export
and save like that, we give all the template json on the app, itself, itsonly json, so its
fine 12MB its fine, and then we give option to slee" (the message ended there). Then: "make it
a priority first, ( we enable the base version on the mobile first and then optmise for that
mobilee, no need for firebase or any. login as of now,  no need online sync for now".

| Step | State |
|---|---|
| Every template's JSON inside the app | done 2026-12-27: 30 files in the APK, the list is read from them (unit tested; the screen itself not seen). The reference vectors (10 MB, `.npz`) are not in the app yet: they are needed when the matcher runs on the phone |
| Home: the user's finished videos, and "new video" | done 2026-12-27 on the emulator (not a phone): the My Reels tab lists the Reels made on the device with Play and Remove, and New Reel leads to the templates |
| Music | the template's own sound by default (owner, 2026-12-27): `make template-audio` copies each reference Reel's audio, unchanged, into `build/template-audio/` (git-ignored, never committed) and the build puts it in the app; the user may change it to their own AAC file or remove it. Seen on the emulator: travel_v10 made with no music chosen, all 228 sound packets of the Reel identical to the reference's. The references' music belongs to its makers: rights must be settled before a Play Store build. The editor can change it too (template's, own file, none; seen on the emulator). No MP3, no choice of where a user's song starts, cuts are not re-timed to it |
| New video: template first, then the user's videos | done 2026-12-27 on the emulator (not a phone): New Reel → choose a template → videos step → Make my Reel |
| Analyse and say how well the videos suit the template | base version done 2026-12-27 on the emulator: each video is looked at once on the device (one vector a second), each shot takes the footage most like its reference, and the result says "N% match, X of Y shots". Not the full matcher (no search over the whole Reel, no subject / shot size / motion / quality checks, no crop); under 80% the app shows the match and asks: Add videos or Make anyway (2026-12-27); HDR videos are left out with a note (not converted); 4K and rotated clips seen drawing right on the emulator |
| "Auto select": pick suitable videos from the gallery for the chosen template | base version done 2026-12-27 on the emulator: asks for gallery access when tapped, looks through the newest 12 videos, adds those that look like the template's scenes and no others (100 s for 35 s of video there) |
| The finished video is saved | base version done 2026-12-27 on the emulator (not a phone): Make my Reel fills, renders and saves to Movies/CopyCut on the device, no server, no sign-in; travel_v10 from three test clips in 35 s, 26 of 26 shots, the reference's layout and title. No music, no cut-outs |
| The finished video opens in the editor | done 2026-12-27 on the emulator (not a phone), nothing reaches a server: Edit on a made Reel or a My Reels row; text, text style, replace, timing, reframe, fade, swap, colour, remove and add clip are worked out on the phone (the Python's rules in Kotlin, 43 cases agree), each edit redraws a small preview (about 25 s for a 10 s Reel there), Undo, Export saves the edited Reel. Added 2026-12-27 and seen on the emulator: snap to beat and keep one section (on templates that carry beats / sections), music change, a cut-out made again after an edit moves its footage. Fixed there: a preview that never finished on travel_v25 (a texture upload reading past its picture at preview size). Making, previewing and exporting carry on when the user leaves the app (a foreground notice; emulator only). Redesigned 2026-12-28 (emulator only): tools as icon tiles, the clip strip shows a picture of each shot from the user's own video, Replace and Add clip choose a video by its picture, a music sheet. Not there: undo history is lost when the app closes |

## Cut-outs on the phone (decided 2026-12-26; base version in the app 2026-12-27, mattes clean on one test shot, real footage not tried)

The 30 templates author 133 cut-outs (61 before the 2026-12-26 sweeps). On the product path
(profiles only, the phone keeps the videos) none is bound: 0 of 61 on both test galleries
(rerun 2026-12-25). The local `match` command makes them with SAM 2.1, the phone path cannot.

Owner, 2026-12-26, asked whether mattes are made on the phone or cut-out templates are held
back from v1: "go with ur recommeded approach". Taken as: build ADR 0009's phone path
(EdgeTAM + connected-region cleanup, model gate accepted 2026-12-10). Runtime:
onnxruntime-android, already approved for the looks model (2026-12-25), so no new
dependency. Not waived: the owner's blind side-by-side review of the disagreeing prompts
(ADR 0009 gate b) and gate 5 on a real phone.

| Step | State |
|---|---|
| EdgeTAM as ONNX files: image encoder, first frame (box prompt + mask decoder + memory), tracking step (memory attention + decoder + memory) | done 2026-12-26, desktop only: `python -m copycut_analyzer.phone_cutouts export build/phone-models/cutouts` writes `enc.onnx` 18.8 MB, `first.onnx` 23.4 MB, `track.onnx` 47.5 MB (float32; any number of memory frames and pointers) |
| A desktop loop over the exported parts that reproduces the original's mattes | done 2026-12-26: `phone_cutouts.loop` (the spec for the phone's loop), run through onnxruntime by `phone_cutouts check`. Two reference clips (v15 frames 100-123, v23 frames 17-46, one boxed person each): the same matte as transformers' EdgeTAM on all 54 frames (agreement 1.0000, logits within 0.003), 0.6 s a frame on this Mac's CPU. With weights stored in half precision the v23 track drifted (0.83 at worst), so the files stay float32 |
| The phone's own frame preparation (1024 px square, normalised) against the processor's | done 2026-12-27 (`cutoutInput`): unit test against `Sam2VideoProcessor`'s values on three made-up frames, within 3 levels |
| The same loop in the app | done 2026-12-26 (`analysis/Cutouts.kt`: `follow`), its bookkeeping unit tested against the desktop test's cases |
| Run it on the emulator against the original's masks | done 2026-12-26 (emulator, API 36, arm64, 2 GB; NOT a phone): 10 frames of a reference clip, one boxed subject, agreement 1.0000 with the original model's masks, logits within 0.001; 1.7 s a frame there. `phone_cutouts fixture` / `compare` and the debug RenderActivity's `cutoutsFixture` repeat it |
| Mask → matte frames in the app (connected-region cleanup, guided upscale, PNG frames) | base version 2026-12-27 (`matteOf`, `CutoutMaker`): PNG frames from smoothly enlarged logits, drawn by the phone renderer. NO cleanup of stray regions, NO guided upscale. Emulator: v14's closing car cut out and drawn where the reference has its white shape, at first grainy and ragged: that was the model's own answer to the box (same on the desktop). Fixed the same day: the first frame is followed a second time, stray regions dropped, small holes filled, the edge decided with a one-pixel ramp; the car is now a clean solid silhouette like the reference's. Still no guided upscale |
| Which cut-outs to make, and of what | base version 2026-12-27: Make cuts out whatever stands where the template's subject stood (`subjectBox`, 79 of 133 cut-outs have one) in the shot's own footage, and leaves the cut-out out when nothing clear is there (faint answer, tiny, lost on the way). No detector on the phone: a subject elsewhere in the picture is missed; the desktop's rules (size, shape, title cover, person-free plate) are not applied |
| Gates: matte decision vs SAM 2.1 small, owner's blind review, speed and memory on a real phone | open |

The Android editor already tells the user when a matched project has unfilled cut-outs, and
stops before upload when a project references a mask the clip-only upload cannot carry.

## Per template

Screen column: gallery fit with the look check ON, rerun 2026-12-26 with every picture vector
made again (clips and reference shots) from exactly converted colours, the way the phone makes
them (ffmpeg's default conversion ran 2 levels dark), and with 130 stale reference vectors
refreshed (templates edited after their vectors were made: Himachal 84, v30 15, v31 12, v28 6,
v24 5, v14 3, v22 3, v9 2). The "Seen" notes below were written on the picks of the earlier
vectors: the edit structure they describe is the template's and is unchanged, the clips chosen
are mostly other ones now (see "Matching"). Rerun again the same day with the look rule
below (the search takes windows that look like the shot; line 0.64): Japan 29 of 30 allowed,
coast 17 of 30. Japan = 33 clips profiled
with picture vectors and captions, as the product makes them. Coast = the 7 coast/temple clips
with vectors but no captions (so its numbers run low). A template needs 80% and no empty shot;
"refused" means no video is made. "blocked" rows also lack their cut-outs. The earlier screens
(100% nearly everywhere) were run on profiles without vectors, with the look check silently
off: see "Matching" below.

| Template | Screen | Cut-outs bound | Seen | Open defect | Next task |
|---|---|---|---|---|---|
| himachal_v1 | blocked; Japan 97%, coast 84% refused | 0 of 5 | 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): strips, title, opening band and feature shots match | cut-outs; with 30 clips for 58 four-frame montage shots the same clips return every second or so (gallery size, not a template defect) | cut-out decision |
| v6 | blocked; Japan 100% (rerun 2026-12-26), coast 86% (before these changes) | 0 of 4 | 2026-12-25, Japan match beside the reference (without cut-outs): ring grid, inset, strips and all word titles match. 2026-12-26, read frame by frame and rebuilt: the opener's two-frame flicker (black / grey negative / colour negative) with the peak kept through it and in front of TAKE, ME / TO behind the traveler, the lake's grey-negative entry at 294, the traveler's negative flicker at 284-288; desktop renders with reference stills beside the reference, the peak and negative traveler cut-outs made by the matcher's matte step (not on a user gallery, not on a phone) ; MY, Minds, AWAKE, I, FEEL, SO as white difference-blend letters (new `blend: difference`), ink boxes within 1 px of the reference's, desktop render over the reference's footage | cut-outs; the phone's white difference text is one GL blend function, unit tested only: needs an emulator or phone run; not checked: whether the export package's transparent overlay keeps a blend over a clip exported on its own track (the same question for the `screen` shapes in v12, v14, v19, v22, v33); the reference's condensed face is heavier than the bundled one; the Love words' display faces | cut-out decision |
| v7 | blocked; Japan 97% (screen rerun 2026-12-26 after the rebuild, 48 shots), coast 68% refused (before the rebuild) | 0 of 3 | 2026-12-25, Japan match beside the reference (without cut-outs): rows, inset and diagonals match. 2026-12-26, read frame by frame and rebuilt: every panel enters over-exposed for 1-4 frames, every window strip (intro 4, snow window 7, inset 3, closing 8) has its own first frame and pale pop-in, the closing meadow is five leaning bands, leads are white shapes for 1 or 3 frames, a third lead (the waterfall traveller, 54-59) added. Desktop renders with the reference as footage and over flat colours agree on frames and places | cut-outs not rendered; not seen on a user gallery or on the phone; thin dark lines between the meadow's bands (224-231) not drawn | cut-out decision |
| v8 | blocked; Japan 100%, coast 100% | 0 of 8 | local SAM render 2026-11-25; 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit matches; closing windows are the flagged approximation. Side labels fixed: they were the right height but 60% too wide (a narrow face where the reference's is condensed); now the bundled condensed face within 0.2% of the reference's boxes. Centre windows fixed (frames 180-221, tile by tile against the reference): the night window that opens inside the daytime half for 21 frames was missing, two cues were 1-2 frames late and the last step filled two tiles the reference leaves dark; now the same tiles on the same frames, the night window showing the night shot's own clip at the same moment 2026-12-26: the sunset peak's cut moved to 289 (was 291) with its two-frame warm light leak, desktop render beside the reference. 2026-12-26, per-cell sweep: five white subject shapes the key lacked (two figures 18-19, the river 153-154, the runner 160-161, the mirror 219-220, the hilltown traveler 274-275, who then stands over the truck shot until 278), the valley road's picture back for 152-154 and 161, another picture for one frame twice in the ridge's windows (213, 215); the two window pictures rendered over flat colours beside the reference, the cut-outs not rendered | cut-outs on the phone path | cut-out decision |
| v9 | Japan 85% (screen 2026-12-26 with the five flicker shots, which are too short to be judged on their look; 86% before), coast 36% refused | none | no | 2026-12-25, Japan match, desktop preview beside the reference at every shot's middle: layout, tile reveals, grid lines match. Title fixed: it was a lighter face, 15% short, without the white "THE ART OF" and without its blink-in; now within 0.3% of the reference's ink boxes and on the same frames. 2026-12-26: the centre tile's flickers built (one frame back to the opener at 45; five held two-frame pictures at 106-115), desktop render over flat colours beside the reference | second gallery; two market tiles flagged unlike on Japan (day temples for night stalls) |
| v10 | Japan 100%, coast 69% refused | none | no | 2026-12-25, Japan match beside the reference at every shot's middle: grid build, title and the single shots match | returns now use the same clip (Japan fit 96%: one return flagged unlike). Second gallery |
| v11 | Japan 95%, coast 81% | none | 2026-12-25, coast match beside the reference (desktop preview): edit structure holds on the second gallery (7 clips, so shots repeat) | 2026-12-25, Japan match beside the reference at every shot's middle: cuts and lyric titles match | the reference's teal sky is its footage, not recreated as a look. Second gallery |
| v12 | blocked; Japan 100%, coast 86% | 0 of 8 | 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit matches. 2026-12-26, read upright frame by frame: the steering wheel is a cut-out that slides in over the valley (98-117; the key had a growing ellipse), the rain road jumps on in its clip at 239, the village rider slides in ahead of the cut (306-316) and off after it (370-373), the lookout traveler stays in front of the valley's wipe (51-62), four lead starts corrected, the cloud shot cuts in at 370; only the wheel's slide rendered (a still as footage, beside the reference) | cut-outs | cut-out decision |
| v13 | blocked; Japan 100%, coast 63% refused | 0 of 7 | 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit matches 2026-12-26: the night summits' white pre-reveal (129-130) and MOON behind the summits built as two cut-outs, desktop render with the matcher's mattes beside the reference; per-cell sweep 2026-12-26: a white WE joins WHERE at 156 (WHERE never sat centred), BOTH arrives white two frames early (164) over the lodge turned grey with the walkers' hill as a white shape, a second small picture shows in the snow window (231-232) after two frames of its subject in white, the friends' flash is two frames and their picture starts at 284; BOTH refitted to the reference's ink box (within 3 px); words rendered over the reference's footage, the new cut-outs not rendered | cut-outs | cut-out decision |
| v14 | Japan 100% (screen rerun 2026-12-26 with its cut-out), coast 62% refused (run before it was added); blocked for its one cut-out only (a one-frame white outline before the closing shot), the rest plays without it | 0 of 2 | no; per-cell sweep 2026-12-26: the park inset's sitter as a white shape in a red box on its last two frames (199-200) added, not rendered | 2026-12-25, Japan match beside the reference. Key corrected frame by frame: station shot ends at frame 28 (was 29), the negative blinks (25 on, 26 off, 27 on; the bridge shot two frames each from 132; the camera shot off again at 46), black and white starts with the first negative frame (was a slow ramp), the red half stays to frame 8. 2026-12-26, three flagged effects built and each compared with the reference through the real renderer (desktop preview): the red on negative frames 25, 45, 136-137 and 140-141 is a red layer blended as screen (the reference's plain negative under it comes out within 3 levels of the tinted frames' mean colour); the white outline of the closing shot's subject on frame 346 is a one-frame white cut-out in a red box (matte made by the matcher's SAM step from the reference's own frames: the white shape shares 0.97 of its area with the reference's); BROOKLYN is now set in Impact's stand-in, 2.4 times as tall, cream as measured (ink box within 1 px, ink overlap 0.77, was 0.74) | the dashed lines, numbers and tracking boxes drawn over several shots are the reference's own graphics, left out and flagged. The reference's black and white is lifted (about luma to the power 0.45 on the bridge shot), ours is plain luma: no gamma track exists. The outline has not been seen on a user gallery (Japan has no vehicle standing clear). Second gallery |
| v15 | blocked; Japan 96%, coast 100% | 0 of 28 | 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit matches. 2026-12-26: the traveller's first white flash (86-87, over the ridge shot) added; not rendered; the 21 two-frame leads of the opening montage (each shot's foreground or subject ahead of its cut, frames 2-85) added as cut-outs, read off the frames, not rendered; the fence viewer's first white shape (183-186) added and the closer's moved to 270-273, not rendered | cut-outs | cut-out decision |
| v16 | Japan 100%, coast 92% | none | 2026-12-25, coast match beside the reference (desktop preview): edit structure holds on the second gallery (7 clips, so shots repeat) | 2026-12-25, Japan match beside the reference at every shot's middle: preview run, closing shutter and font-cycling title match | second gallery |
| v17 | blocked; Japan 100%, coast 63% refused | 0 of 3 | 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit matches 2026-12-26: the back-view montage's missing cuts at 232 and 235 added (three shots where the key had one), read off the reference | cut-outs | cut-out decision |
| v18 | blocked; Japan 100%, coast 100% | 0 of 27 | local SAM render; 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit matches. 2026-12-26: the 21 two-frame leads of the opening montage added as cut-outs (as v15), not rendered; the traveler's first white shape (86-87) and the snow walker's (266-267) added, the temple's moved to 202-208 (the key had 199), not rendered | cut-outs on the phone path | cut-out decision |
| v19 | Japan 100%, coast 80% | none | Japan preview 2026-12-21 | 2026-12-25, Japan match beside the reference at every shot's middle: title, credit and the black-and-white portrait match; earlier: light trail starts over a seated crowd, not headlights; pool shots without swimmers; light trail drawn on the emulator (fixture passes) | the four pine cuts now come from one clip. The credit is the reference creator's handle. A gallery with a headlight shot |
| v20 | Japan 95%, coast 76% refused | none | no | 2026-12-25, Japan match beside the reference at every shot's middle: cuts and smear shots match; many clips repeat (33 clips for 60 shots) | a gallery with action shots |
| v21 | blocked; Japan 100%, coast 100% | 0 of 6 | Japan draft 2026-11-23; 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit matches. 2026-12-26: the dusk traveller's white pop-in (210-211) added; not rendered | five staggered plateau figures unfinished; the dusk ridge is empty before the pop-in in the reference, ours shows the traveller from 192 | cut-out decision, then `docs/HANDOFF.md` |
| v22 | blocked; Japan 95%, coast 69% refused | 0 of 1 | local SAM render; 2026-12-25, Japan match beside the reference (desktop preview, without the cut-out). Title fixed: it was a lighter, wider-set face without the small words; now the heavy face within 0.5% of the reference's ink box, with "ONE / WEEK" (frames 62-79) and "WITH / HER" (80-110) under its ends. 2026-12-26: the city push rebuilt as five held stills at stepped size and smear (was a smooth zoom), desktop render beside the reference | title cover weaker than the reference; the title's outline over the people is built (2026-12-26, `style.outlineRel`; desktop render and emulator vs desktop SSIM Y 0.9978) but not yet seen over a user's cut-out; the title face is a stand-in (ink overlap 0.84, six other faces tried, none closer than 0.88); the push's smear per still is by eye | cut-out decision |
| v23 | Japan 100% (screen rerun 2026-12-26 with the cut-out's hidden shot), coast 91% (run before it was added); blocked for its one cut-out only (the opener's return in the last 0.6 s), the rest plays without it | 0 of 2 | 2026-12-25, coast match beside the reference (desktop preview): edit structure holds on the second gallery (7 clips, so shots repeat). Black bars added: the reference closes bars in from top and bottom three times (frames 367-471, 534-602, 664-706), the template had none; now the top bar's height matches on every frame but one; per-cell sweep 2026-12-26: the woods walker's white shape over the car two frames early (15-16) added, not rendered | 2026-12-25, Japan match beside the reference at every shot's middle: cuts, letterbox and the black-and-white run match; the closing composite (frames 696-755) is three angled panels of different shots over the lake, then the car inside them: now built: three leaning panels fade in left to right over the lake (frames 695, 702, 708), placed as in the reference on six compared frames, both galleries (desktop preview); the opener's car that assembles in front of them from frame 739 and the tree trunk over the left panel are flagged, not built (the car would be a cut-out with no shot of its own); the creator's name title over the lake is not copied | the tilted shout beside the traveler (frames 72-80) is now built, 2026-12-26: its place, tilt and size follow the reference frame by frame (measured on its yellow pixels; settled frames: length 0.2214 of the width against 0.2211, tilt 14.7 against 14.8 degrees, middle within 0.002), typed out over two frames, Orbitron Black stretched 1.75 tall with a blurred orange copy as its glow (League Gothic, tried first, was twice as tall and half as wide). Compared on the lettering rendered alone (desktop preview), not yet on a full match render. Still flagged: the reference bends it along an arc, pops its letters in one by one and starts it behind the traveler's head. The phone renderer now draws both layers (a blurred text layer was listed, not drawn): on the emulator against the desktop delivery render, the two layers over a flat colour, SSIM Y 0.9987 at worst over the 9 frames with text, the difference a rim round the letters and nothing in the glow. Emulator only, not a phone. The lettering lying on the road beside the car (frames 60-70) is now built, 2026-12-26: a text layer with a corner pin (new schema block, text layers only), its four corners found on every frame by drawing the same letters through the pin and comparing with the reference's teal ink. The reference's own word through the real renderer covers 0.75-0.78 of the combined ink on frames 62-70; what is left is the face (Oxanium ExtraBold, the closest of six open square faces tried). It wipes in from the right over frames 60-61 as measured, with a hard edge where the reference's is soft (flagged), and its default word is TRAVEL because the reference spells the creator's name. Looked at on the lettering rendered alone, not yet on a full match render. Phone: drawn on the emulator, against the desktop delivery render SSIM Y 0.9988 at worst over 84 frames, an outline round the letters the only difference. Emulator only, not a phone. The opener's car that returns over the closing panels (frames 737-754) is now built, 2026-12-26: a held cut-out of a hidden shot linked to the opener's clip, full frame as the reference has it, building up in tiles over frames 737-744 (the reference builds it from the car's own parts: flagged). Local render with the reference's own opening frames as that clip and the matcher's SAM matte: the car lands on the reference's place (0 px off at frame 754), over the panels, held to the end. On the Japan gallery the matcher gives the hidden shot the opener's clip at a later moment and leaves the cut-out out with a note (no clip there has a vehicle standing clear), fit still 100%; so the effect has not been seen on a user gallery. Phone: a cut-out, so it waits on the cut-out decision like the others. Left flagged on v23: the tree trunk over the left panel. Second gallery |
| v24 | blocked; Japan 100%, coast 76% refused | 0 of 10 | local SAM render: 3 of 10; 2026-12-25, Japan match beside the reference (desktop preview, without cut-outs): cuts and whips match. Title fixed: it was a lighter face about 40% too small; now the heavy face within 0.1% of the reference's settled lettering | no food or balloon shots in either gallery; the title's letters drop in one by one in the reference, ours fades down as one (flagged); the next shot's rounded, translucent window is drawn as a plain one (not measured) | cut-out decision; a food gallery |
| v25 | Japan 100%, coast 70% refused | none | 2026-12-25, coast match beside the reference (desktop preview): edit structure holds on the second gallery (7 clips, so shots repeat) | 2026-12-25, Japan match beside the reference at every shot's middle: letterbox, pans, flashes match; earlier: title needs an extra-condensed font | flight and pan returns now use the same clip. Second gallery |
| v26 | blocked; Japan 100%, coast 84% | 0 of 8 | local SAM render: 7 of 8; 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): letterboxed opener, single shots and the five-panel collage match | cut-outs on the phone path | cut-out decision |
| v27 | Japan 100%, coast 100% (85% before the same-clip links) | none | 2026-12-25, coast match rendered (desktop preview): structure holds 2026-12-26: jump cut at 330 added (same clip); every word is now white difference-blend text as in the reference (the key had flat inks), desktop render over the reference's footage. The phone draws white difference text with one GL blend function (built 2026-12-26, unit tested only): v27's words on the phone still need an emulator or phone run | 2026-12-25, Japan match beside the reference at every shot's middle: word placement and washes match (the words are our own copy, as flagged); coast fit is now 78% (refused): was 85% before the same-clip links | second gallery |
| v28 | Japan 93% refused (screen 2026-12-26, 31 shots), coast 65% refused (before these changes) | none | 2026-12-25, Japan match rendered despite the refusal, beside the reference (desktop preview): cuts and zoom rushes match. Title fixed: at its old size "THIS IS LONDON" was wider than the frame and lost its first and last letters; now the bundled geometric face within 0.2% of the reference's lettering, the subtitle in the hand-drawn face at the reference's size. 2026-12-26: built what the eye shot was missing (two captions under the eye, eleven clips inside the iris) and the closing shot's large, soft three-frame entry; desktop renders beside the reference | eye macro: no gallery has one (required detail, correct refusal); the reference swaps the title for the creator's channel plug from about frame 250 (not copied: the title stays); the iris clips have a hard edge and a fixed place (the reference feathers them, and the eye pushes in slowly); the new layers not seen on a user gallery or the phone | a gallery with an eye close-up |
| v29 | Japan 100% (76% refused before the same-clip links), coast 100% | none | both galleries 2026-12-21; 2026-12-25, coast match beside the reference (desktop preview): edit structure holds on the second gallery (7 clips, so shots repeat) | 2026-12-25, Japan match beside the reference: cuts and the three-strip stack match (two strips flagged unlike); before them Japan was refused (an animal, a vehicle and three scenery shots unlike the reference); coast still 100% with unrelated footage | a gallery with animals; see "required details" |
| v30 | blocked; Japan 100% (rerun 2026-12-26), coast 94% | 0 of 4 | 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): cuts and bands match. Text fixed: the title was 9% short and set too wide, "day" a hairline script (now the bundled hand-drawn face, slanted, at the reference's size), and 16 small captions the reference shows on four shots were missing (opener labels, frame-rate tag and two-line quote; place, weather and diary tags on the walker; resolution, city and year on the map shot; code and "back to home" on the closer): all added as editable text at the measured places; per-cell sweep 2026-12-26: the walker also shows as a grey negative for one frame at 73 (the key had 75 only), added, not rendered | 2026-12-26, every cut read frame by frame against the reference: the cut into the bird shot rebuilt (glitch on the outgoing map shot, bird from the flash frame, wavy window frame by frame over a slate surround; shapes within 0.1% of the reference's); the glitch cuts at 170, 219, 243 and 265 rebuilt the same day (slices on the outgoing shot's last frame, the entering shot smeared and blurred per frame as fitted on renders, shot boundaries moved, the landmark fading in over the bus as a cut-out); the next shot's phone screen coming in early (306-313) built the same day: the map shot starts eight frames sooner inside a leaning window at the reference's corners, grey, fading in while the friends shot dims, lifts and is crushed dark, one of the friends cut out in front of it (rendered over the reference's own frames beside the reference: mean brightness inside the window within 2 levels on every frame, corners within a few pixels; the cut-out itself not rendered, and the tree and grass the reference also keeps in front are flagged); every other cut fitted per frame the same day (the wash at 99-100, the double exposure at 112, the whip at 123-130, the crushed last frames at 148, 193-195 and 313, the entries at 149, 196, 289, 314 and 359), each checked on a render beside the reference; three effects the blocks cannot hold are flagged with a stand-in (the walker's swirl at 97-98, the other footage inside both whips); the camera viewfinder over the friends shot (290-313) built the same day: corner brackets, battery, tape with ring reels, REC with its light on 294-303 only, a counter and the motto as editable text, 26 layers placed from the reference enlarged (rendered alone over a flat colour beside the reference: every mark on the reference's place and weight, on the right frames; the counter's digits are too small to read and are a stand-in; the marks' smear on 290 and 292 and the REC word breaking up on 312-313 are drawn faint and whole, flagged); the rain cloud beside the weather caption built the same day as four shapes (outline, inner line, ten dashes; fitted on the reference's own pixels, rendered alone beside the reference: the outline lies on the reference's), and the walker's captions now dim or vanish on the swirl's two frames as the reference's do (97-98; by eye); STILL OPEN: nothing of this seen on a user gallery yet; cut-outs; the walker captions' face is a stand-in about 5% wider than the reference's; "day" is revealed by a wipe, letter by letter in the reference; white captions are hard to read over bright footage | cut-out decision |
| v31 | Japan 100%, coast 84% | none | 2026-12-25, coast match beside the reference (desktop preview): edit structure holds on the second gallery (7 clips, so shots repeat). Caption fixed: bold italic in the reference, ours was upright, regular and 12% wide; now within 0.1% of its lettering | 2026-12-25, Japan match beside the reference at every shot's middle: caption, cuts and letterbox match; the Go titles were not on the sampled frames | second gallery |
| v32 | blocked; Japan 100% (rerun 2026-12-26), coast 50% refused | 0 of 5 | local SAM render: 4 of 4; 2026-12-25, Japan match rendered despite the refusal, beside the reference (desktop preview, without cut-outs): base edit, title and labels match | 2026-12-26, both tile reveals read frame by frame (each tile against the settled shot and the frame before) and rebuilt: every tile now arrives on the reference's frame (the pub's last three and two of the closer's were a frame or two late), nine tiles arrive washed out for one frame (a white veil over the tile, opacity fitted per tile; the reference also lets a fifth of the outgoing shot through, flagged), the pub's last tile first shows one frame of other dark footage (a dark tile, flagged), and the pub is shown with thin black gaps between its nine tiles until its shot ends (12 bars, each from the frame the first tile beside it shows); rendered with stills of the reference as footage beside the reference, frames 94-103 and 185-204: the same tiles in the same state on every frame. The sticker over the lunch shot is an animated cartoon figure, someone's drawing: not copied, a plain rounded shape of its colour follows the figure's box frame by frame (86-99; it was 0.05 of the frame too tall and stayed a frame long); the warning's "shoe graphic" does not exist in the reference. The rest read the same day, every frame's change and likeness to the one before against the key's cuts: all sixteen cuts sit on the reference's frames; the drink shot is one clip with three jump cuts (115, 120, 129), now four shots linked to one clip; the next shot's food shows three frames early over the train (75-77), cut out, in colour then as a negative: built as an `object` cut-out of that shot with a held invert (plain invert fits the colours within the reading's noise; not rendered: there is no cut-out of food to try it on); the outfit silhouette ran a frame long (170-171 now); the arcs, red boxes and figures drawn over the train shot follow points in the reference's footage and are flagged, not built. STILL OPEN: none of this seen on a user gallery; the lunch shot's reference vectors include the sticker; the food lead needs a food cut-out from the user's clip, which the detector rarely finds | cut-outs on the phone path | cut-out decision |
| v33 | blocked; Japan 100%, coast 100% | 0 of 2 | local SAM + API replay; 2026-12-25, Japan match beside the reference at every shot's middle (desktop preview, without cut-outs): base edit and the credit match | cut-outs on the phone path | cut-out decision |
| v34 | Japan 100%, coast 100% | none | both galleries 2026-12-21; emulator 2026-12-25; 2026-12-25, coast match beside the reference (desktop preview): edit structure holds on the second gallery (7 clips, so shots repeat) | 2026-12-25, Japan match beside the reference at every shot's middle: sideways footage and cuts match; earlier: no waterfall finale; near-duplicate neighbours without vectors | a gallery with two waterfall shots |

No template has soundtrack audio in the catalog (rights-cleared tracks are not chosen yet).

### Same clip in several shots (built and labelled 2026-12-25)

Several references come back to one clip or cut several times inside it. The owner approved an
optional `slot.sameClipAs`; the matcher fills such a group from one clip, at different moments.
Every template's look-alike shots were looked at side by side: 30 links in 15 templates
(`templates/authoring/same_clip.py`; the unclear pairs left out are listed in
`templates/CLAUDE.md`). Japan gallery, match only: 29 of 30 linked shots take their group's clip
at a separate moment; v24's train departure falls back to another clip. v29 now passes on Japan
(76% refused → 85%); v10 96% (was 100%).

Left: the first shot's pick does not leave room for later ones, so the reference's order is
often lost; a linked shot only sees windows that pass on their own (v24); only v19's result was
looked at in a render; second gallery; nothing changes in the phone app.

Review method: `build/launch-review/review.py vNN` (local, not committed) matches the template
to the Japan gallery, renders the desktop preview and writes sheets with the reference above
ours at every shot's middle. It samples one frame per shot: one-frame effects are only seen
where a shot was then stepped through frame by frame (v9's title, v14's negatives).

### Small captions the per-shot sheets cannot show (swept 2026-12-25)

The review sheets show one small frame per shot, too small for corner captions: v30 lacked 16 of
them (fixed). Every other reference was then swept for text held over its footage: per shot, the
darkest value each pixel takes while the shot plays (moving footage dims, held text stays), read
by Tesseract. On v30 this finds 4 of its 7 caption groups (it misses white text over bright
footage), so a clean result is likely, not certain. Result: nothing beyond each template's own
text layers, except the creator's watermark handle at the bottom of v12 and v13 (deliberately not
copied) and signs inside the footage. v27's words differ from the reference's on purpose (new
copy on the measured cues). v23's perspective lettering on the road and its shout are built (the lettering with a neutral word: the reference's spells the creator's name).

### Cut-like frames the key did not explain (swept 2026-12-26)

For every reference frame: the change from the frame before and the likeness of the two
(96 x 54 grey); a frame that changes like a cut with no layer edge or track key within a frame
of it was looked at beside its neighbours. It finds abrupt changes only, not slow ones.

| Template | Frames | What it was | Result |
|---|---|---|---|
| v6 | 2-10, 294 | opening flicker, lake entering as a negative | rebuilt |
| v7 | 49, 57, 84, 92, 121, 241 | strips, washed entries, a missing lead, the meadow's bands | rebuilt (all panels, not only these frames) |
| v8 | 289 | cut two frames early under a light leak | fixed |
| v13 | 129 | white pre-reveal of the next shot's summits | built (cut-out) |
| v15 | 88 | the traveller's first white flash, 86-87 | added (cut-out). 115 is the keyed smear |
| v17 | 232, 235 | two missed cuts | fixed |
| v21 | 210, 212 | white pop-in of the dusk traveller | added (cut-out). 171 is the plateau's five figures: open |
| v22 | 118 | the push is held stills, not a zoom | rebuilt. 3 is fast footage |
| v27 | 330 | jump cut inside one clip | fixed |
| v10 | 216-295 | the key's own cuts (reference 29.787 fps, key 30) | no change |
| v12 | 100 | the key's clip-opening transition | no change |
| himachal, others | none | | |

### The same sweep on a 4 x 4 grid of cells (2026-12-26)

The whole-frame sweep misses a change that fills only part of the frame (v9's centre tile
got past it). Each of 16 cells is tested on its own; every listed frame was looked at beside
its neighbours. Nothing listed here was seen on a user gallery or on a phone; cut-outs are
keyed, not rendered.

| Template | What it found | Result |
|---|---|---|
| v15, v18 | every opening cut is led by the next shot's subject two frames early (21 each); white shapes shown twice or at other frames than keyed | keyed (cut-outs) |
| v12 | subjects slide in ahead of their shot and stay after it; the wheel is a sliding cut-out, not a portal; jump cut at 239; late lead starts | rebuilt; the wheel's slide rendered |
| v8 | five white subject shapes, the valley road's picture back for 1-3 frames twice, a one-frame picture twice in the ridge's windows | keyed; window pictures rendered over flat colours |
| v13 | WE beside WHERE, BOTH two frames early over a grey picture and a white shape, a second inset, a two-frame flash keyed as four | keyed; words rendered |
| v14, v23, v30 | one subject flash each (199-200, 15-16, 73) | keyed |
| v19, v20, v22, v24, v25, v26, v27, v33, v17 | fast footage, whips, or events the key has | no change |
| v21 | 170-171, the plateau's five figures | open (cut-out design) |
| v6, v7, v9, v10, v11, v16, v28, v29, v31, v32, v34, himachal | nothing listed | |

Still open from it: subjects that slide into their OWN shot after it starts (v12's opener,
valley and meadow) need a plate without them, like v21's plateau: the cut-out design
decision. v8's window choreography after frame 213 stays the flagged approximation.

## Matching: unrelated shots scored as a full fit

- **Picks and the fit score move a lot when the vectors move a little (found 2026-12-26).** The
  exact colours change a clip's vector by 0.1-0.5% on average (cosine 0.995-0.999). With
  that alone (templates with no stale vector, e.g. v23 on Japan) 31 of 35 shots took another
  clip. Over all 60 template x gallery pairs (this change plus the refreshed stale vectors) the fit changed on 35, by up to 16 points either
  way (Japan: 7 up, 9 down; coast: 13 up, 6 down), and allowed / refused flipped on 7 (now
  allowed: v32 on Japan, v22, v26, v27 on coast; now refused: v6, v7, v13 on coast). So the
  80% gate is not a stable judgement of a gallery, and a phone whose vectors differ from the
  desktop's in the fourth decimal can still pick other clips.
- **Why, and why the 0.56 line cannot stay (measured 2026-12-26, not fixed).** Clip vectors
  nudged at random by the phone-vs-desktop amount (cosine 0.9998), six runs, Japan: v28's fit
  ran 70-90% and up to 13 of its 20 shots changed clip. Cause: the search never looks at the
  line the gate uses. Every v28 shot reported unlike (picks at 0.53-0.555) had 198-822 windows
  on offer over the line, the best at 0.66-0.72; picks sit ON the line and tip either way.
  Tried: offer the search only windows 0.02 over the line when a shot has any. The verdict then
  held still (v28 95%, v33 and v23 100% in all 36 nudged runs), but nearly everything passed:
  Japan 29 of 30 at 98-100%, coast 22 of 30 allowed (15 before), v32 on coast 38% -> 100%, and
  by eye that Reel is a London city vlog filled with temple, beach and paddy shots. So 0.56
  only refused unrelated footage because picks fell under it by chance. NOT committed.
  How like its reference shot the best window on offer is (median over a template's shots):
  v32 coast 0.65 (max 0.70); v32 Japan 0.74, v23 coast 0.73, v23 Japan 0.79, v16 coast 0.75,
  v16 Japan 0.78; the picks' medians are 0.59-0.68, far under what was on offer. Next, in
  small steps: (1) label template x gallery pairs by eye as fitting or not (start from the
  reviews in this file); (2) set the line where the best-on-offer numbers of the two groups
  part (about 0.68-0.70 on these six pairs: too few to set it); (3) give the search that line
  with a margin, so picks look like the reference and the verdict holds still; (4) rerun both
  galleries and review by eye. Picks themselves cannot be made to hold still under noise
  (near-equal windows are near-equal); on one phone a rematch is exact, so only our
  phone-against-desktop comparisons see it.
- **First by-eye labels for the look line (2026-12-26; step 1 of the above, started).** For
  every shot of v12, v21, v32 and v34 on both galleries (106 shots) the window on offer MOST
  like the reference shot was put under the reference frame, scores hidden, and labelled:
  yes = same shot size and same kind of subject (25), partly = one of the two (54), no =
  neither (27). Then joined with the scores. At 0.56 every "no" passes (27 of 27). At 0.70:
  22 of 25 yes kept, 11 of 27 no let through; at 0.74: 21 of 25 yes kept, 3 of 27 no let
  through, 23 of 54 partly kept. So one line near 0.72-0.74 separates most, not all: "yes"
  runs 0.69-0.89, "no" 0.61-0.77. The score also carries the gallery (coast 0.61-0.81,
  Japan 0.69-0.89 on the same shots). Limits: my labels, one criterion, four templates, and
  only the best window per shot. Labels are local (`build/exact-looks/labels/`, git-ignored):
  with more templates labelled they become a committed eval in `studio/eval` with its floor.
- **More labels: the look score alone cannot be the gate (2026-12-26).** v19, v26 and v33 added
  (v26's five collage panels and v19's dark opener skipped): 190 shots on seven templates,
  41 yes, 90 partly, 59 no. The separation got worse, not better: at 0.74, 29 of 41 yes kept
  and 12 of 59 no let through; at 0.70, 34 of 41 and 36 of 59; 0.68 is the highest line that
  keeps every yes, and 44 of 59 no pass it. A yes window outscores a no window 77 times in
  100 (coast 83, Japan 70; 68 inside one template x gallery pair). What scores high without
  being alike: the same greenery or colour with another subject (v26 on Japan: a river gorge
  for hikers on a trail at 0.80-0.85, as high as its true matches). So a line can throw out
  plainly unrelated footage (0.68: 15 of 59 no, none of the yes) but cannot say a shot has
  the right subject at the right size. Next: on the same labelled windows, measure how the
  matcher's own subject and shot-size checks (from the clips' descriptions; Japan has them,
  coast does not) rank yes over no, alone and together with the look score, before choosing
  what the gate judges.
- **The matcher's own checks on the same windows (2026-12-26, Japan only: 95 labelled windows,
  28 yes / 39 partly / 28 no; coast has no descriptions).** How often a yes window outscores a
  no window, per 100: look 70; the matcher's reference-likeness term 74; subject from the
  descriptions 73 (it is 1 or 0: median yes 1.00, partly 0.00, no 0.00); shot size 77 (judged
  on only 49 windows); needs 79 (22 windows); framing 50 and interest 48 (no help); the
  window's whole score 80 (medians 0.69 / 0.57 / 0.43); subject + size + look 86 where size
  is judged. As a line: the whole score at 0.55 keeps 22 of 28 yes and lets 8 of 28 no
  through; subject + size + look at 0.65 the same 22 and 8; look at 0.74 keeps 21 and lets 10
  through. So the description-based checks help a little and nothing judges a single shot
  reliably (about a fifth of the right windows refused, about a third of the wrong ones
  passed, on my labels). Two consequences: (1) a per-shot verdict from these signals stays
  rough whatever line is chosen, so the gate should count over the whole Reel and be read as
  rough; (2) the phone has no describing model yet (ADR 0006 step 2), so on the phone only
  the look is available today. Whatever is judged, judge the BEST a gallery offers for a shot
  (or what the search maximises), not an incidental pick: that is what made the verdict tip.
- **The gate made rough and steady (2026-12-26; owner: about 80% footage match is enough, the
  edits must be exact).** `fill.alike_windows`: the search is offered, per shot, the windows
  0.02 clear of the look line, else those over it, else all; a shot the filter leaves empty
  is searched again with all its windows (an unlike clip is reported, an empty shot would
  refuse the video). Line `unsuitable_look` 0.56 -> 0.64: keeps all 41 windows labelled alike,
  drops 5 of 59 unlike; it is a filter for footage from another world, not a judge of a shot
  (0.68 refused 27 of 30 templates on the 7 coast clips). Result: Japan 29 of 30 allowed at
  90-100% (v28 refused: its `eye` shot has no window at all); coast 17 of 30, v32 (the London
  vlog) refused at 50%, v9 36%, v14 62%. Nudge test, 6 runs at each size, v28 and v9 on
  Japan, v32 and v19 on coast: allowed / refused the same in all 48 runs; the fit moves by at
  most one shot at the phone-vs-desktop size (v28 ran 70-90% before). v19 on coast sits on
  the 80% edge (80-85%): a pair one shot from the line can still flip. Not reviewed by eye
  on renders yet: the new picks are other clips than the ones in the "Seen" notes.
- **Sideways shots are compared upright (checked 2026-12-26; an earlier note here said the
  opposite and was wrong).** A shot drawn turned a quarter (`geometry.sourceTurn`: all 98 shots
  of v12, v17 and v34) has its reference crop turned back before its vector is made
  (`signatures.describe`). Six shots each of v34 and v12, embedded three ways against the
  stored vectors: upright 0.996 / 0.943, as drawn in the Reel 0.899 / 0.892, turned the
  other way 0.818 / 0.851. The labels above need no redo.

- **The look check was off in every earlier screen (found 2026-12-25).** "Does this clip look
  like the reference shot" needs vectors on both sides. The Japan and coast/temple test bundles
  had none on the clips, so every template scored 100% and 12 "passed". With vectors the same 7
  coast/temple clips score 27-100% and 12 templates are refused; Japan with full profiles
  scores 76-100%: v29 is now refused (76%: five shots judged unlike the reference, among them an animal and a
  vehicle shot), v28 still refused (the eye macro),
  v20 passes (83%).
  - Fixed: the screen adds the blocker `look_unchecked` and `match_job` writes
    `lookChecked: false` into `fit.json` (and prints `look check OFF`) when the check cannot run.
  - Fixed (owner approved 2026-12-25): the templates' reference vectors existed only in
    `build/embeddings/` (git-ignored), so a fresh checkout or a deployed server had none and the
    check was off for every user. They are now committed as `templates/<name>.npz` (30 files,
    9 MB, numbers only), which `match_job` reads first; a test fails when a template has a main
    shot without vectors.
  - Open: a worker without the SigLIP weights still writes profiles without vectors and says
    nothing; the match then reports `lookChecked: false`.
  - **Open (owner decision):** whether a match whose look could not be checked should be
    refused instead of made.
- With vectors, V34's wrong finale scored 0.773 and 0.680 likeness, above the 0.56 floor.
- **Required details by caption do not hold up (2026-12-25).** V19 draft requiring
  `headlight(s)/headlamp(s)` on `offroad_headlights`: Japan 100% → 95% rejected, coast/temple
  75% rejected (both correct). Positive control: the reference `v19.mp4` profiled as a clip and
  added to each gallery. Its own headlight shot (8.9 to 9.53 s) did **not** fill the slot. Two
  causes: captions are 2 s apart, so a 633 ms shot has none of its own; and the nearest caption
  reads "A red jeep driving down a dirt road", never naming the lights. A requirement that the
  reference itself fails would refuse every user, so the V19, V29 and V34 drafts stay out of
  the catalog. V28's eye requirement has the same weakness and no positive gallery.
- **Text-to-picture check tried, not adopted (2026-12-25).** SigLIP text vectors against the
  stored 1 fps frame vectors: "a vehicle with its headlights on" scores 0.135 on the reference's
  headlight second (next best second 0.092), but unrelated cached clips reach 0.129 and 0.113.
  "a waterfall": the one caption-confirmed clip 0.099, others up to 0.102. No usable margin on
  whole-frame vectors. Not yet tried: scoring crops, or a labelled positive set.
- Next: a small labelled set (10 to 20 clips each with and without headlights, waterfalls,
  animals) is needed before any detail gate can be tuned. No such footage is in `build/`.

## Reference analyzer (not on the v1 path)

Users do not upload references in v1 and all 30 templates are hand-made, so analyzer cut
accuracy does not change what ships. Status 2026-12-24: 690 of 763 cuts within one frame
(0.904), 139 extra of 829 (0.168); target 0.95 and 0.10.

Review by eye of every missed and extra cut, v6 to v17 (about 110 of 212; v18 to v34 not done):

| Cause | Where | Whose error |
|---|---|---|
| Staged reveal: the key starts the clip at first appearance, the analyzer cuts at take-over or once per strip, tile or rectangle | v7 109-113, 207-252; v8 most; v9 158, 167, 228; v12 117, 144/148, 228-296; v14 9, 162, 167, 265, 288; v17 197, 243, 321-359 | analyzer, the largest group |
| White cut-out silhouette read as the cut | v7 10/12, 54; v8 18/20; v13 31; v15 95, 270-278 | analyzer |
| Look flicker, light leak, drawn overlay or text matte read as cuts | v6 12, 583, 585, 668; v13 3, 13; v12 434-441, 500, 521-525 | analyzer |
| Dissolve or whip pan missed or late | v6 309; v12 30/38, 51/54; v13 210; v14 29; v15 126, 165 | analyzer |
| Key disagrees with the pixels | v6 296 (cut seen at 294); v8 291 (289); v12 392 (wipe first seen at 395); v7 111 (strip seen at 109) | key, owner to check |
| Key coarser than the picture | v7 strips keyed one by one at 3-8 but as one region at 236-252; v8 152-155 three-frame flash back; v14 38-50 graphic strobe, 267 title card; v17 232-236 two short flashes | convention, owner to decide |

Reading: most of the gap is staged reveals, each needing its own fit; about ten items are key
or convention questions. Review sheets are rebuilt by `rev.py` (session scratchpad, not kept).

## Phone renderer on the emulator (2026-12-25, API 36, software GL; not a real phone)

- **V19 light trail**: `light_trail_fixture.py` rendered by the debug `RenderActivity`, nothing
  listed as not drawn; `check` passes (14 frames, worst trail overlap 0.860, median colour error
  3.0). First Android run of that fixture.
- **V34 on real clips** (coast/temple match, seven clips: 4K and 1080p, 25/30/50 fps), 344 frames
  against the desktop preview of the same project, SSIM Y:
  - Found: the opener was a still. The platform reader stopped at 8.3 s of a fragmented 4K MP4,
    so the phone held source frame 249 for the whole shot (desktop: frames 279-301). Fixed by
    reading samples with Media3's extractor; a clip whose frames end early now fails the render
    instead of freezing. Mean 0.891 → 0.957; the opener's frames now equal the desktop's.
  - Found and fixed: clips that are not 30 fps showed a different source frame from the
    desktop on about one frame in six, and a 29.97 fps clip would have been one frame late
    throughout. The desktop rounds the asked time to the clip's own time unit, then shows the
    last frame started by then; the phone took the nearest frame. Rule copied and proven on
    `apps/android/tools/frame_rate_fixture.py` (13 frame-numbered clips): 260 of 260 frames
    equal. V34 against the desktop delivery render, after the opener: mean 0.973 → 0.991,
    frames under 0.95: 54 → 3 of 313.
  - Found and fixed: the soft 4K opener was the encoder, not the scaling. A still 4K frame
    scores 0.9925 against the desktop (0.9940 with the colour look) and keeps the same fine
    detail (match to the source 0.977 phone, 0.987 desktop), so the one-step scale is fine. On
    the moving opener the emulator's encoder spent 7 KB a frame for 20 frames (the desktop
    spends 132 KB). With the quantiser capped (`MAX_QP` 24 in `FrameRenderer.kt`) it spends
    about 120 KB: opener 0.927 → 0.969, the other 313 frames 0.988 unchanged, all 344 frames
    0.983 → 0.986, file 29 → 31 MB (desktop 22 MB). At 20 the opener reaches 0.979 but the
    file grows to 35 MB; not taken. Emulator's software encoder only: a phone's hardware
    encoder may ignore the cap or not need it.
  - Open: the first frame after one cut (frame 278, `trail_walker`) is the lowest left, 0.948
    (0.87 before the cap). Probably the desktop's first-frame race found below; not re-rendered.
  - Found, NOT fixed (desktop renderer): footage in the desktop render is 2 luma steps (about
    2.3 of 255 levels) darker than its source at every brightness; flat backgrounds are exact.
    Flat grey patches stored as luma 71 / 126 / 188 come out 69 / 124 / 186 on the desktop and
    72 / 125 / 188 on the phone. It happens where Remotion reads the video frame
    (`toneMapped={false}` changes nothing), measured on this Mac only; the Linux worker is not
    measured. A correction in our code would be wrong wherever the shift is absent, so none
    was added. Reading levels back with ffmpeg's RGB conversion shows the same 2-step error
    on some sizes: compare stored luma, not converted RGB.
- **The seven other templates without cut-outs** (v9, v10, v11, v16, v23, v27, v31), each matched
  to the Japan gallery (all fit 100%) and compared frame by frame with the desktop delivery render:

  | Template | Frames | SSIM Y mean | Lowest frame | Not drawn before → now |
  |---|---|---|---|---|
  | v9 | 241 | 0.983 | 0.961 | 19 shapes → 0 |
  | v10 | 317 | 0.987 | 0.968 | 0 |
  | v11 | 609 | 0.984 | 0.962 | 6 titles → 0 |
  | v16 | 705 | 0.986 | 0.963 | 0 |
  | v23 | 755 | 0.985 | 0.964 | 0 |
  | v27 | 699 | 0.986 | 0.965 | 2 shapes → 0 |
  | v31 | 426 | 0.983 | 0.963 | 0 |

  - Found and fixed: the phone did not draw shape layers (v9's white tile flashes and grid
    lines, v27's gradient washes) or titles with a tilt and wipe (all six of v11's lyrics). Now
    drawn (`Shapes.kt`), as are shapes with a brightness track (v25's 12 flashes) or a blur
    (v18's glow, v33's 5 streaks): all 109 shape layers in the catalog. Those 18 were checked on
    a fixture of the templates' own layers over a real clip, not in their templates (v18, v25
    and v33 need cut-outs): 120 frames, SSIM Y mean 0.9962, no 64 px block more than 2.9 levels
    from the desktop.
  - SSIM does not show a missing flat layer: v9 scored 0.960 on a frame with a whole white tile
    missing. Renders are now also compared by plain pixel difference per frame.
  - Found and fixed (desktop): the first frame of a shot cut from a fragmented MP4 (the
    gallery's clips are) was sometimes the key frame after it, differently on each run: two
    delivery renders of v10 differed at a cut, and 18 frame-numbered cases gave three different
    answers in three runs. Rendering one frame at a time is right and equal on every run;
    `final_render` now does so for the delivery MP4 (v10 54 s instead of 47 s, v23 158 s instead
    of 106 s). The preview still renders three at a time. With it
    no cut in the seven templates differs from the phone's.
  - Found, NOT fixed: the emulator turns decoded BT.709 video into RGB with the BT.601 matrix
    (teal 94/191/185 → 100/202/184, red 200/60/40 → 186/48/41, greys exact), whichever decoder
    is used. In v9's most strongly corrected shot that is about 10 levels in red and green
    against the desktop, which matches the reference colour maths. It is in the emulator's
    video-to-texture step, outside our code; whether a real phone does it is not known.
  - The desktop's 2-step darkening (above) is on limited-range clips only; full-range clips
    come out exact.
- Screens (local): `build/launch-catalog-triage/japan-full.json`, `coast-768.json`, `japan.json`.
- Evidence (local): `build/launch-v19-android-parity`, `build/launch-v34-android`,
  `build/frame-rate-fixture`, `build/launch-4k-scale`, `build/launch-emulator-catalog`,
  `build/keyframe-start`.

## Phone-only path (ADR 0006; owner 2026-12-25: this is the product)

What the owner asked for: gallery access once, the phone analyses the videos itself, picks
videos, suggests templates, and recreates the template's cuts, transitions and edits with them,
with no request to the cloud. What exists, and what each step still needs:

| Step | State | Next |
|---|---|---|
| Analyse a video on the phone (cuts, motion, looks, what it shows) | not built; today the server does it from an uploaded proxy | the looks model runs in the app on the emulator and gives the desktop's vectors exactly (31 frames, cosine 1.0000; ADR 0006 results; frames were handed over ready-made, not decoded on the phone); the phone's own frame preparation is built and matches an exact calculation (five clips incl. 4K, rotated, 29.97 fps: cosine 0.9993 at worst against the desktop with exact colour conversion; since 2026-12-26 the desktop converts colours exactly too and all 30 templates' reference vectors are made that way, so the committed check passes against the real desktop code: cosine 0.9993 at worst, was 0.9731); 10-bit / HDR video is refused; next the frame measures; Florence-2 (captions, boxes) is too slow for a phone and needs its replacement measured (gates 2 and 3) |
| Scan the gallery | not built; today the user picks videos one at a time | a video permission instead of the picker, a background queue (newest first, on charge), progress the user can see |
| Match and suggest templates | not built on the phone; the server matches one chosen template | run the matcher from profiles on the phone; a suggestion is the templates ranked by their fit score (already computed per template) |
| Cut-outs | not built on the phone (0 of 61 made) | the cut-out model on the phone's runtime, writing matte frames the phone renderer already draws |
| Render and save | renderer built and measured on the emulator only; the app still uploads pieces to the server to export | export through the phone renderer, reading the user's videos in place; HDR clips need a tone-map step the phone renderer lacks |

## Not verified anywhere yet

A real phone (H.264 High, speed, 4K decoder limits); the app's own preview and export flow on a
device; any cut-out template on Android beyond one emulator case; production upload, retention
and deletion; soundtrack on a real track.
