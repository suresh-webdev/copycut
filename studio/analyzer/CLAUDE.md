# studio/analyzer — reference Reel → template JSON (the Reel processor)

Takes a Reel a user likes and produces a template that passes `validate_project`, with
`provenance.createdBy = "analyzer"` and warnings for what it could not detect.

    make analyze REEL=<file>     # → build/analyze/template.json  (~20 s without models; SAM 2.1 cut-outs add ~60 s)
    make eval                    # analyse the Himachal reference and score it against the key

## What it handles today

One style family: footage in a band on a plain dark background, hard cuts, regions that pop in
side by side, and text that appears at least once on the bare background. On the Himachal
benchmark it finds 76 of 76 cuts with zero false fades, the six strips with their closing mask,
the re-opening mask, all four texts (content, position, size, own start/end, scramble), the
key's font (Gill Sans, nearest of the installed candidates), beats within a median 29 ms of
the key (42 of 42, no extra), 9 of the key's 11 clip `startBeat`s, the same 64 masked clips
and the key's 5 cut-outs (timing, links, white silhouette; SAM 2.1 mattes).
Its template rebuilds the reference at SSIM 0.9936 with its cut-outs rebuilt from layers
(0.9954 before they were detected; hand key: 0.994), measured with
`python -m copycut_eval.reconstruction --template build/analyze/template.json --out <dir>`.

**Those numbers come from one Reel that the settings were tuned on.** They do not show the
analyzer generalises. Treat any other Reel as unproven until a hand-made key exists for it.

## Files

| Path | Role |
|---|---|
| `analyzer_config.toml` + `config.py` | Every threshold, with comments. |
| `ingest.py` | Gate (ffprobe + limits), proxy/audio ffmpeg commands, and `reference_for_analysis`: the frame grid every stage reads (see "Frame timing" below). |
| `profiles.py` | ffmpeg reduces each frame to 1-pixel strips ("profiles"): row occupancy, changed rows/columns (any colour channel), edge columns, mean colour, masked means. No Python image library. |
| `layout.py` | Band per frame, episodes, dark-footage fix, keyframe simplification. |
| `cuts.py` | Full cuts (spike rule; `recovered_cuts` adds the ones it cannot see: the end of a busy run, a one-frame picture break inside busy footage (`_dip_cuts`), the empty beats of a montage cadence and a cut inside a smear on both sides, and drops the spikes of such a transition), region pops (rectangle of changed columns), boundary snapping. |
| `spurious.py` | Boundaries that are not edits (pure). `motion_not_cuts` (right after the cuts are found): a spike that keeps the picture (`[cuts] same_picture`), whose change goes on at `same_goes_on` of it on the next frame with the picture still there (`same_holds`), is motion starting (stuttering footage, a whip or zoom setting off); one that changes little and leaves the picture alike either side is a flicker (`flicker_*`). `layout_panels` (right after the pops are confirmed): a panel popping the same columns again within `settle_frames` arrived washed out and starts on the last pop; a panel's sides sit on the frame edge, a half, third or quarter of the width, or its shot's pops tile the frame edge to edge (strips of any width, gaps under `tile_gap`), unless the pop is at least `wide` across (a clip with margins). Anything else is a rectangle of motion (a subject crossing a still shot, a wipe's edge) and is dropped; its frame is not turned back into a cut. `no_single_frames` (after the hidden cuts): of two cuts on consecutive frames the earlier goes, and a pop on the frame before a cut, since no key region lasts one frame; negative windows are left to `effects.py`. Numbers in `studio/eval/THRESHOLDS.md`. |
| `text.py` | Glyph groups on a text-only frame (ink = strongest RGB channel, so red text counts; lines taller than `max_line_height` of the frame are footage), style from pixels, OCR with the Tesseract binary at several enlargements (best mean confidence wins). On a text-only frame only words read with at least `[text] read_conf` are kept (`read_groups`); unreadable bright shapes give a LOW_CONFIDENCE warning instead of a junk layer. |
| `overlay_text.py` | Text drawn over moving footage (full-frame Reels): held vertical strokes over a changing picture on a grey proxy → candidates linked in (x, y, time) → full-size "held" text-only crop → lines by connected shapes (a descender may touch the next line) → OCR with a confidence gate and at least two letters/digits per reading (a single character is a number plate or logo the camera follows: v23's "4"/"x") → each text followed through every frame by its own glyph colours → duplicates merged (same place and time, or part of a longer reading). The nearest font is always used (`nearest=True`): the held crop keeps some footage glow, so even the right family scores ~0.4. |
| `fonts.py` | Nearest font (`css_font` turns a candidate like "Helvetica Neue Bold" into CSS family + weight; punctuation is left out of the comparison): renders each configured candidate with Tesseract's `text2image`, fits size and tracking, compares ink coverage. |
| `transitions.py` | Fade / dip-to-black vs hard cut at each boundary, fitted on small luma grids. |
| `audio.py` | Band-split log-spectral flux onset curve, tempo, dynamic-programming beat tracker. |
| `build.py` | Measured pieces → template JSON (pure). |
| `signatures.py` | Slot signatures (after `analyze`, in `run.main`): SigLIP 2 zero-shot `shotType`/`subject`, `colorMood`, `refFrames` embeddings → `embeddings.npz` next to the template. Needs `make models`. A shot is sampled on its longest run of frames that show it as it is, when it has one (`clip_sampling.clear_run`, 2026-12-26): its own clip shape fully open (a tile reveal, v30's early window: through a clip still opening the crop is a sliver of the shot or the shot in another look) and no `motionSmear`, `radialSmear`, `blur` or `sliceAmount` on it (a transition's frames: the start sample, two frames in, often sat inside a smear-in, the end sample inside a whip out). Before, 13 layers in v7, v8, v9, v21 and v26 had a vector taken through a half-open clip (new against old 0.61-0.99), and shots in v12, v15, v18, v19, v24, v25, v26, v30 and v33 one from a smeared frame (0.61-0.98; v20, v22, v28 and v31 carry such tracks but no sample moved by more than 0.1). A clip that never fully opens (v23's panels) or a shot blurred for all its time is sampled as before. Japan gallery screen: v9 90% → 86% (its tile reveals), no other template changed. Negative and hidden frames are left out the same way (`invert` on, `opacity` 0: v6's opener is black or negative on eight of its first twelve frames and its start sample was 0.80 alike to its middle), and in `free_span` a cut-out of the shot's own footage, laid where the shot has it and in its own look (a subject kept in front of a title: v6's peak, v22's people), no longer counts as covering the shot (`clip_sampling.own_subject`; v22's title shot was sampled on its last 3 frames, now on all 67). 2026-12-26: 40 shots in 13 templates moved (new against old 0.71-0.99), Japan gallery screen: v13 96% → 100%, no other template changed. Reference frames are read with swscale's exact colour path (`_EXACT_RGB`; the default is 2 levels dark), as the matcher and the phone make a clip's looks: change one and the other must follow, then regenerate every `templates/*.npz`. `embed_template.with_linked`: a shot under other layers for all its time (the hidden source of a cut-out) has no picture in the reference; linked to another shot's clip (`sameClipAs`) it takes that shot's vectors (v23's `departure_return_source`). A frame with `brightness` over 2 is an over-exposed entry and is left out too (v7's panels), and a shot whose clip never opens fully (v7's leaning bands) is still sampled off its smeared, negative, hidden and over-exposed frames; only v7's 18 shots moved. |
| `embed_template.py` | `make embeddings`: reference-frame embeddings for an EXISTING template (e.g. the hand-made Himachal key) via `signatures.describe` on a copy (hand labels untouched) → `build/embeddings/<template>.npz` for the footage matcher. |
| `phone_looks.py` | The phone's looks model (ADR 0006): `export` writes SigLIP 2's image tower alone as ONNX (opset 17, float32 in and out, unit vector out; weights stored in half precision and cast back to float32 on load: 177 MB, byte-identical on a second run), `fixture` writes model-ready frames and today's vectors, `check` compares a phone's vectors with them (gate: cosine ≥ 0.98 per frame). Dynamic 8-bit weights fail that gate (0.73-0.77). |
| `phone_cutouts.py` | The phone's cut-out model (ADR 0009): `export` writes EdgeTAM as three ONNX files (opset 17, float32): `enc` (a 1024 px frame → three feature maps), `first` (features + a box → mask, pointer, memory, score) and `track` (features + earlier frames' memories, their slots and pointers → the same four); 90 MB together. transformers keeps this bookkeeping in a session object; `loop` is all of it as plain arrays (each frame is given the prompted frame plus up to 6 tracked frames of memory and 15 of pointers) and is the spec for the app's loop. `check` runs the original and the exported files (onnxruntime) on the same frames and fails under 0.98 matte agreement on any frame; two reference clips give 1.0000 on 54 frames. Half-precision weights (46 MB) drift on an unsteady track (0.83 at worst): not used. Large tables the exporter writes once per layer are stored once (`_share_constants`). Facts that cost time: these weights give pointers NO time encoding (the config flag is off; `parts` refuses weights that differ), the prompted frame's memory takes the LAST row of the time table, the memory step's output is (1, 1, 4096, 256), and two empty mattes must count as agreeing. `fixture` / `compare` do the same for the app's loop on an emulator or phone (apps/android/CLAUDE.md). The phone's frame preparation is not covered: every check feeds both sides the processor's frames. |
| `motion.py` | Camera motion of a clip: phase correlation on 2x2 quadrants of a greyscale proxy → pan/tilt/zoom/orbit/handheld/static. |
| `cutouts.py` | Cut-out layers (after `analyze`, in `run.main`): partial-change events on a proxy of the footage box, explained as hold-over / pre-roll / white silhouette; mattes from `cutout_mattes.py`. `unreliable`: detection firing more than `[cutouts] max_per_second` (3/s) or costing more than `max_span_ratio` (3x the video) in SAM work is reading the layout, not subjects (v4's collage: 84 in 12 s, 38x, >1 h of GPU; real Reels ≤ 1.14/s and 0.6x) — no cut-out is kept and a LOW_CONFIDENCE warning says so. |
| `cutout_layout.py` | The template's footage layers as proxy-pixel `Region`s (footprints, closed-mask frames, grid cells) for `cutouts.py`, and `cutout_layers`: the cut-outs' layer JSON (z above what they cover, white silhouette opacity keys). |
| `cutout_mattes.py` | SAM 2.1 video masks prompted with each cut-out's event area, skipping frames where the subject did not change → `cutout_mattes.mkv` (grey, FFV1) next to the template. Needs `make models`; without it the layers are still found, no matte is written. |
| `effects.py` | Picture effects (inside `analyze`, before the template is built): negative flashes. A frame anti-correlated with the one before toggles polarity; a frame next to a toggle that matches the frame before in neither polarity (`invert_cut_corr`) is a cut the spike rule missed (its rise test compares with the toggle's full change: v33's 10 and 205) and is added to the cuts. Within each shot the toggles split it into alternating segments and the smaller side (each at most `invert_max_ms`) is negative, so a shot may start negative; a shot with one toggle counts only where its negative meets one across a cut (v2) or a hidden cut, else it is a cut to footage that looks negative (v6's 307 after 296). Each window carries its cut, if any, and its shots' limits: the detector's extra cuts inside collapse to that cut and clips of other shots are never merged; `invert` windows on both clips and `zoom_blur` where the frames around the cut go soft (v2's beat transition). `late_cuts`: a cut whose frame still shows the shot before it (grid correlation >= `late_cut_same`: a flash or grade switching on changes as many pixels as a cut) moves to the frame, at most `late_cut_frames` later and never across another boundary or a negative window, that matches the frame before in neither polarity (v14's 70 -> 71; 29 keys: 526 -> 535 regions, 928 -> 920 produced). `cuts_after_whiteout` then moves a cut on a white-out (footage box bright and flat, `whiteout_bright` / `whiteout_flat`), or `whiteout_reach` frames before one, to the frame where it clears (v25's burns); `settled_cuts` runs both. White flashes (`white_flashes`, over the footage box: the whole box or one column third): the light switches ON in one frame (≥ `flash_share` of cells above `flash_bright`, `flash_rise` brighter than before; for a third, the other thirds unchanged, else it is a cut to a bright shot), may hold while lit, and ends where it stops falling (`flash_settle`) within `flash_max_ms`. Drawn as a near-white `flash_N_<unit>` shape with its opacity measured per frame against the settled picture; its two detector cuts go when the shots either side correlate (`flash_same_shot`). Structure-only run vs keys (per frame and third): v15 and v18 all 4 flashes in the right third (recall 1.00, precision 1.00 / 0.86, the extra is 278's faint last frame), v14 recall 0.67 at 0.95 (misses back-to-back flashes), v9 unchanged. Sweep of all 33 references: every other hit is a real light hit (v5's eight one-frame flashes, no key; v30's frame 336, missing from its key; v25's 8 of 12 `burn_*` frames, which the key draws as a cream-to-orange gradient, drawn here as white). Bars along the top or bottom edge flashing alone (`band_flashes`, whole frame, after the footage-box flashes: `band_flash_height` 15-45% of the frame, the other rows holding): v14's bars around its panel at 162 and 167 (key: same frames, 0.28/0.23 high), v7's strips arriving washed out at 79 and 84 (no key layer); nothing on the other 27 keys, test2 or test3. Not found: v14's 2 (the panel changes at once) and 18 (the whole frame flashes around a red box). |
| `preroll.py` | Cut-outs shown ahead of their cut (called from `effects.settled_cuts`, on the 96 px grey proxy): a cut that replaces only part of the picture (`[effects] preroll_part_min`-`preroll_part_max`) and leaves a textured share alone (`preroll_kept`) moves to the frame, at most `preroll_reach` later, where the part it left alone changes too (`preroll_rest`, `preroll_frame`). v18's and v15's subjects two frames early, v13's white silhouettes, v8. Flat cells are not counted as left alone (sky reads unchanged across any cut). 29 keys: 689 -> 690 cuts, 148 -> 139 extra (`studio/eval/THRESHOLDS.md` 2026-12-24). Not handled: a silhouette held 3+ frames (v13's 31-34), a cut-out that swaps without a cut after it (v7's 54, v22's 62 and 80). |
| `insets.py` | Insets (inside `analyze`, last step before presets expand; skipped on a grid mosaic): footage popping in over a running clip without spanning the frame's height. On a 160 px colour proxy of the whole frame, a pop is a frame whose changed pixels fill one rectangle (`fill`) while the rest changes no more than before; each profile is read inside the other's run, so a title changing on the same frame does not blur the box. It arrives washed out for 1-3 frames (the clip starts on the last; the first may show only part of the box) and lasts until each half of its box changes at once (it left), later pops or column panels hide 90% of it, or a full cut. Kept only when it sits on halves/thirds/quarters of the frame or is centred with a margin all round, the box is textured footage before and after (not a colour bar, flash or the dark background), the rest of the frame is not dark (a cut inside a letterbox) and its border scores `seam` at BOTH ends of its life on a 4x grey frame (tiles revealing one incoming picture lose it as the neighbours arrive). A base "cut" on a frame an inset explains is merged away (`move_layer_edges`). Layers are `inset_NNN`, a copy of the clip they cover, above every clip. 29 keys: 26 insets on 5 Reels, 20 matching the keys, none on the other 24 (numbers and what is still missed in `studio/eval/THRESHOLDS.md`). |
| `wipe_bands.py` | Slanted wipes (inside `analyze`, with the strip runs: not on a mosaic, more than one episode): from a mostly black frame, at least `wipe_min_bands` parallel bands light one at a time and stay; one shared slope is fitted to the newly lit areas (`wipe_fit`), neighbours share edges, and the video regions inside the run are replaced by full-frame clips with `polygon` clips. Flat slopes are left to the row and column paths. Bands may also fill outward in any order when they sit side by side (`_side_by_side`, `wipe_touch`; v7: centre, left, right, ...). A band arriving white (`wipe_flash_luma`) gets a near-white `<band>_flash` shape with the band's polygon for those frames, and its clip starts when its footage shows (v7: all five flashes on the key's frames). The wipe also ends once sudden changes (`wipe_jump`) have covered `wipe_cover` of the frame (v7's rows taking over: 184, key 185); a clip running past the end is moved to start there. Proven on two Reels (v7, v17) and synthetic tests; not handled: bands wiping over footage instead of black (v17's crossbars). Columns: each third of the frame replaced once, alone (`column_on` / `column_off`), becomes a full-frame clip masked to that third, unless another path already has a narrow layer there (the hand keys use boxes on v6/v15 and masks on v17). |
| `grid.py` | Grid mosaics (inside `analyze`): evenly spaced thin lines → one `grid` shape layer; per-tile switches grouped into reveals (closed when every tile has switched) → base clips rebuilt with `grid_reveal` and the outgoing clip playing on under the tiles; tiles switching more than once (a collage) get an UNSUPPORTED_EFFECT warning (v4). |
| `florence_text.py` | Stylised text (after `analyze`, in `run.main`): Florence-2 base (MIT, pinned) reads a frame every `sample_ms`; readings linked across samples; scene text (moves, small), non-Latin misreadings and frame-tall boxes (invented text on dark frames) dropped; texts the pixel paths have are skipped. Size gates use the smallest box read (frame-tall) and the largest (big enough). Readings are linked to the box last read (or centred in each other: a font change resizes a title around its centre), the most frequent reading wins and the box is each side's median; many letters in a narrow box are invented (`min_letter_width`). Fill = the `ink_share` of the box farthest from the colour around it. A big text lasts as long as its colour mask keeps the letters of the frame it was read on (`mask_same`): re-reading the mask gave nonsense on test3's flag-textured title. A text read alike in `steady_reads` samples replaces pixel-path layers lying `replace_inside` within its time that read otherwise or are brief; others stay (Himachal's scramble, v2's subtitle half under a sign in the footage). A pixel-path text Florence never reads, while it reads other big text at its centre in `contradicting_reads` samples (half of those in its time), is dropped: v5's two junk "fic." layers, freeing "I THINK", "I DIED" (read "IDIEI"), "HEAVEN" (read "EAVEN") beside "ACCIDENT"; "CUZ", "THIS", "MUST", "BE" are not read (stray letters only). Read in fewer samples: LOW_CONFIDENCE. v16: one "Konkan" 5.4-10.43 s, #FDD21E (key 5.27-10.53 s, 39 font layers, #FFCB23; was "INKS"); test3: the red title 0.63-2.87 s, #D21812, read "CHITA" (its N is drawn like a Π; Tesseract on the mask fails too) with LOW_CONFIDENCE, two 16 px junk lines gone; v3 loses a "WWW.WWW..." junk line and joins "ROGRESS"/"RESS". Signs and screens in the footage are dropped when the text box moves with the picture around it (`motion.text_in_footage`: around >= `scene_around` px a step, the box within `scene_alike` of that either way; signs 0.95-1.12, titles over moving footage 0.28-0.55, v14's animated title 2.1), unless the box grows or shrinks more than `scene_resize` across its readings (v6's zooming "ALIVE"; this also keeps some signs whose read box varies); over a still picture nothing separates them and the text stays (test3's "14" on a phone screen). Font not measured: UNSUPPORTED_EFFECT per layer. All 29 travel keys (text layers alike, overlapping in time, within 0.1 of the key's position; a key's consecutive same-word layers count once): 62 of 109 key texts, 138 produced, 76 not in a key (2026-12-08 before this work: 58, 237, 179). A text read in fewer than `steady_reads` samples whose centre is more than `brief_off_centre` of the width from the middle is a sign in a still shot (`text_rules.brief_sign`; v22's vending machine, v14's shop fronts), unless a later reading there holds its words. Many remaining extras are real text the keys leave out (v22's "ONE WEEK WITH HER", v27's lyric words, v13's credit); the rest are signs read steadily over a still picture. A line growing word by word (v11: "Can't", "Can't take"; "my", "my Eyes off") keeps each earlier reading up to where the longer one starts (`text_rules._grows_into`). Only big texts read in fewer than `steady_reads` samples are extended by their colour mask: white letters over a bright sky matched it before they appeared. Mac GPU in half precision (~0.6 s a frame). |
| `endings.py` | The Reel's ending (inside `analyze`): a fade to black (the band's bright pixels ramp down to the end while it stays full height) becomes `fade_out` instead of a shrinking mask, and bars closing from top and bottom to a centred sliver are mirrored (`mirror_bars`). |
| `tile_reveals.py` | Tile transitions whose grid lines show only for a moment (3x3 to 6x6): tile order from each tile's arrival, drawn as a `tiles` clip plus a brief `grid` shape. Lines must cover `[grid] brief_line_share` of their length (v26's panel edges reach 0.41, real grids 0.75+). Tiles without lines (v8) are not found. |
| `smears.py` | Blur, swipe and zoom-blur transitions (last, with tile reveals; skipped on a mosaic): edge detail drops and drains toward a shot change (`ramps`: a shot that is merely soft stays level). Kind, angle and strength are fitted by drawing each candidate as the renderer does. A shot change hidden inside a blur splits the clip, sharing its mask. Weak (see `studio/eval/THRESHOLDS.md`): every blur it writes carries LOW_CONFIDENCE. Dividing detail by frame contrast was tried and lost most real blurs. |
| `mono.py` | Black-and-white clips (last, before presets expand): inside each clip's box, the median distance of lit pixels' colour from the middle colour (`[effects] grey_spread`); dark, washed-out and flash/burn/cut-out frames take their neighbours' state; written as a held `grayscale` track. 29 keys: 74 of 146 key grey frames (v13, v19 whole; v25 flickers); tinted grades with a coloured subject or title (v12, v18, v23) and gradual drains (v14, v18) are missed. |
| `run.py` | The pipeline and CLI. Templates are written as 1.1 (ADR 0003): every step emits presets and blocks itself (`fade_in`/`fade_out`, `negative`, `zoom_blur_in/out`, tiles `clip` + `reveal`, a `grid` shape layer, `silhouette_white`); `build_template` and `run.main` expand them before validating. A step that moves a clip edge uses `copycut_schema.preset_ops.move_layer_edges` so its windows follow. |

## Beyond the benchmark family (2026-11-18, five more Reels in `templates/videos/v1-v5.mp4`)

- **Text over footage** (`overlay_text.py`): v2 all 8 texts (title, subtitle, two corner
  labels over 24 s, heading, 3 paragraph lines), v3 its 6-text red title block. On Himachal it
  adds nothing (it re-finds 3 key texts, merged into the bare-background ones).
- **Both text paths together**: a text found by both keeps the bare-background reading and
  style, over both time ranges (v3's title is over footage from 1.3 s, bare at 3.1 s). The
  bare-background path tries each text-only run until one holds text (a fade in from black
  is "text only" too).
- **Split-screen panels**: a run of columns that SPIKES while the rest changes no more than
  before is a pop even when the other panels keep moving; a "cut" confined to some columns is
  such a pop. A pop's region ends when a later pop covers it. Since 2026-11-28 a pop must sit on
  the layout (`spurious.py`): of 157 pops on the 29 keys only 13 matched a key region.
  v3's sliding collage is only approximated (panels as pops, not slides).
- **Insets**: a base clip whose footage leaves dark margins on both sides
  (`[layout] inset_margin`) gets that width (v3's framed photo, 12-13 s).
- **Insets over a clip** (`insets.py`, 2026-11-27): v6's and v13's ring of eight cells around
  the subject, v7's three full-width rows, centred picture-in-picture (v14, v13). Not yet:
  insets that arrive on a cut, are built strip by strip, sit off the layout fractions (v26's
  corner panels) or move (v7's small windows).
- **Negative flashes + whip** (`effects.py`, v2): 58 clips instead of 66 fragments; each beat's
  invert-out / whip / invert-in is one cut with `negative` windows and `zoom_blur_in/out` presets.
- **Grid mosaic** (`grid.py`, v4): the 8x6 grid and 6 reveals (tile order measured); four of
  them are photo collages, flagged.
- **Repeated frames** (30 fps footage in a 60 fps file, v5): the spike rule compares with the
  frame before a repeat (`cuts._previous`); v5 went from 123 clips to 45.
- **Stylised text** (`florence_text.py`, v5): "I THINK", "I DIED" (as "IDIEI"), "ACCIDENT",
  "HEAVEN" (as "EAVEN") found, misreadings flagged; "CUZ", "MUST", "THIS", "BE" (mostly hidden
  by the presenter) are not.
- Not yet: italic, sepia, tinted black-and-white and bright-arrival flash DETECTION (`mono.py` finds plain grey) (the schema and renderer have them),
  glitch / flash / star-wipe detection (v5), text behind the subject (v5), picture-in-picture
  that moves or grows (v5 at 4.5 s: still read as pops), v3's sliding collage, cut-outs that
  leave the band (v1).

## How the key ideas work

- **Frame timing**: a template runs at a whole rate (24/25/30/50/60) and every time in it is
  frame / rate (`build.ms`); beats are the soundtrack's real ms, and the renderer plays both.
  So a frame number is a time only if the reference's frames sit on that grid. Rule
  (`[ingest] max_drift_frames`, 1 frame = the cut tolerance), applied by
  `reference_for_analysis` inside `analyze` and around the model steps in `run.main` /
  `embed_template`: when the frames, counted at the whole rate, end within one frame of
  their real time, the reference is read as it is and keeps its frame numbers (v6, 29.97 fps
  for 22.8 s: 0.68 frames, the hand keys' convention, which `copycut_eval.reconstruction.
  frame_timed` plays back; v34, 30.0017: 0.02). Past it the reference is resampled
  (`fps=<rate>`, soundtrack copied): each frame goes to the grid frame nearest its real time
  and a frame repeats where the grid runs ahead (v10, 29.79 fps for 10.7 s: 2.3 frames;
  315 frames become 317). Of v6-v34 and the benchmark only those three are off a whole rate.
  Not covered: a 29.97 reference longer than ~33 s is resampled here while `frame_timed`
  still plays its key by frame number (no such reference yet).
- **Measure inside the band only**, so the band opening or closing is not mistaken for a cut.
- **A cut is a spike**: a large share of the band changes, far more than on the frame before.
  Fast motion stays high for several frames and so does not spike.
- **Cuts without a spike** (`cuts.recovered_cuts`, judged with the coarse luma grid's
  frame-to-frame correlation). A whip or burn keeps the band changing and stops on the cut:
  the last frame of such a run (near-total change, at least `run_end_drop` x the next frame's)
  is a cut when it shows another picture than the frame before (`run_end_likeness`; a negative
  or flash ending keeps it) and than the last frame before the run (`run_end_same_shot`; a
  car crossing the shot ends on the same view). A montage over fast footage: found cuts every
  `p` frames, linked while each beat between them changes `cut_fraction` of the band, are a
  cadence from `cadence_min_cuts` on when most gaps are exactly `p`; its empty beats become
  cuts unless the picture held or a cut sits next to them, and of overlapping cadences only
  the one with the most found cuts fills (v18: 4 frames, not the 2 and 6 its early subjects
  suggest). 29 keys: regions 440 -> 481 of 801, no new unmatched cut (`studio/eval/THRESHOLDS.md`).
  A cut inside busy footage (`_dip_cuts`, v22's 290, v23's 405): the band changes `dip_fraction`
  or more, so no spike, but the picture breaks on that frame only: unlike the frame before
  (`dip_likeness`) while that one matched its predecessor and the next two frames hold
  (`dip_holds`; a flash goes away again). 29 keys: 587 -> 592 of 801.
  A cut inside a smear on both sides (`_lead_cuts`, v24: the next shot's subject slides in over
  the outgoing shot): the band is busy before and after (`lead_busy`), the picture is another
  one on that frame (`lead_likeness`, a thin margin: cuts <= 0.65, non-cuts from 0.69) and
  holds on the next (`lead_holds`); a streak of unlike frames gives its last frame, none when
  it already holds a cut. A found cut where the picture stays, 2 to `lead_reach` frames from a
  cut that changes it with the band busy between (and no other cut that close), is part of
  that transition and is dropped. 29 keys: 512 -> 524 of 801, v24 2 -> 8 of 17; its wipes
  (30, 75, 284, 303), 269 and the smear windows themselves are not detected.
- **A region pop** is a contiguous run of columns that changed over the full band height while
  the rest stayed still; its sides are snapped to columns that carry an edge on most rows.
- **Dark footage shrinks the measured band** for exactly one clip. Because that error is
  one-sided and aligned to the clip's cuts, it is replaced by the neighbours' trend.
- **The band animating over still footage is a `mask`**, never a `geometry` resize. This is
  assumed, not measured, for this family. Dark footage covering only part of a clip (a run of
  frames ending or starting on a cut) is undone the same way as a whole dark clip.
- **Beats**: ffmpeg splits the audio into octave bands; the onset curve is the mean rise of log
  band energy; beats are chosen globally by dynamic programming (Ellis 2007). The old greedy
  follower anchored on the strongest early onset and could not follow the phase shifts between
  sections, which put it ~0.3 s off the key in the intro and the features section.
  A track that starts out of digital silence (a song excerpt) jumps to full level: that rise is
  the edit point, not a hit, so its two steps carry no onset. It used to add a beat at 110 ms
  and pull the intro beats 64-145 ms off; without it they are 6-40 ms off the key.
- **`startBeat`** is set when a beat falls up to 4 frames after a clip's cut or 1 before it.
  Cuts closer than half a beat to a neighbouring boundary are subdivisions (the 16th-note
  montage, the intro strips popping ~3 per beat) and get none; the key does give two strips one.
- **A few dark rows at the footage's edge** (feat_02: 3 px): where the band edge is in the same
  place (±2 px) on both sides of a clip the layout is not moving, so any shrink over 1 px in
  that clip is footage. The end of the band opening (mont_58, 3.5 px) keeps its mask because
  the edge moves across it.
- **Text colour** is the median of the glyph core, not its mean (edge pixels pulled it to #FCFCFC).
- **Each text is followed on its own** (glyph mask brightness vs the ring around it); frames
  where the footage is as bright as the glyphs give no evidence and are skipped. A steady
  brightness ramp is a `fade` in/out, changing glyphs without a ramp are a `scramble`.
- **Fonts**: small text (under `font_min_height_px`) cannot separate families and takes the
  Reel-wide best family (area-weighted). Size comes from the matched font's own ink height,
  and `position` is the centre of the renderer's layout box (ink centre moved by the font's
  side bearings and ascent/descent, measured from an "H"-bracketed render).
- **Soft transitions** are fitted only between the neighbouring boundaries, on grid cells that
  show footage the whole time; the longest window that fits wins, and it is reported only when
  its residual is ≤ 25% of the hard-cut residual. On the benchmark the nearest rejected
  candidate sits at 80%.
- **Cut-outs** never leave the band here. They show as a PARTIAL change: one area changes
  abruptly while the rest of the band is still (`[cutouts]` event rules), which a cut or a pop
  never does. Walking back from the event over cuts/pops that covered the area: if the area
  stayed there (diff < 32, a regrade under a soft edge still moves ~15-25; judged inside the
  subject's outline eroded by a pixel, since a handheld edge moves and on a narrow overlap that
  rim alone was 23%: the hero hold at 16 failed and the eval lost its white silhouette from
  2026-11-21 to 11-27), the subject was HELD; the layer starts at the first boundary or event inside the clip it came from (other
  footage is drawn over that clip from there) and `continues` it unless the area already
  jumped at that start. Otherwise the subject is a PRE-ROLL up to the next cut, linked to the
  incoming clip when its area changes at most half as much as the rest at that cut. A held
  area that turns white is a layer with the `silhouette_white` preset whose opacity keyframes come from its
  brightness between the white frame and the plate it settles on. Hold-overs are resolved
  first (they claim the events at their start and fade). Benchmark: 5 of 5 key cut-outs, same
  start frames, `continues` and silhouette as the key; the flash ends at 43 (measured) vs the
  key's hand-set 46. SAM 2.1 is prompted with each event's area as a MASK (box + points
  scored 0.40 vs 0.76 IoU on the hikers) and propagated both ways; frames where the subject's
  own area did not change reuse the last mask (36 of 92 frames go through the model). Mask
  IoU vs the key's difference key 0.52 (static event area: 0.48). The step takes ~60 s on an M-series
  Mac (MPS, fp32, ~1.5 s a SAM frame; ~140 s when other model jobs share the GPU).

## Not detected (each is stated in the template's warnings)

- What a cut-out shows: only `foreground` (the matte spans the band's bottom edge) is read
  from pixels; everything else is `object` + `LOW_CONFIDENCE` (benchmark: 2 of 5 match the
  key). Cut-outs that leave the band, move between regions or start mid-clip without a
  partial change are not looked for.
- Wipes, zooms and other soft transitions besides fades, dips, tile reveals and blurs
  (`smears.py`, weak): reported as hard cuts.
  Dissolves the cut detector itself misses are not looked for (only detected boundaries are
  fitted).
- `shotType` and `subject` are SigLIP 2 zero-shot labels (generic prompts in
  `[signatures.prompts]`), not a trained classifier: on the benchmark they agree with the
  hand labels for 28% (shot type) and 64% (subject) of the clips; the wide / extreme_wide
  boundary (which the key itself draws inconsistently) is the main disagreement. The step
  adds ~20 s to `make analyze` (6 s model load; more on a busy machine). Weak labels get a per-layer
  `LOW_CONFIDENCE` warning and `provenance.confidence` carries the mean label probability.
  Montage clips that are only a sliver of footage (the band opening) or mostly overlay text
  cannot be labelled: their confidence is 0. Template text rows are cut out of the crops (not a corner-pinned text's: it stands in one part of the picture, and v23's road lettering spans 30% of the rows beside the car), and
  frames under a higher layer (strips, cut-outs) are skipped, so neither decides a label or
  the camera motion.
- Camera motion below `move_rate` (feat_09's slow tilt) is reported static; a dolly is
  reported as a zoom; motion in 4-frame montage clips rests on 3 frame steps.
- The exact font: only the nearest installed candidate (`FONT_APPROXIMATED` per text layer).
  Candidates are macOS family names; `text2image` is part of the Tesseract install on macOS,
  but Linux workers need Tesseract's training tools and their own `font_dir`/list. Without it
  the default family is reported.
- Text over footage that stays still with the footage (both still): no evidence separates them.
- `endBeat` on clips (the key sets none either).
- Small-text letter spacing is fitted per word from its ink width; at 13 px a pixel of width is
  ~0.01-0.02 em, so it differs from the key's hand-tuned values by that much (0.015/0/0.054 vs
  0.03/0.02/0.03). The coverage-weighted ink height of those words is 13.0 px, so their size
  (0.0145) is kept rather than the key's 0.014.
- Moving or scaling layouts (sliding panels, a growing inset is only per-clip boxes),
  non-dark backgrounds, and the effects listed under "Not yet" above.
- Beat phase where the music has equally strong hits on every 16th note is ambiguous from
  energy alone (one 7-beat stretch on the benchmark is ~80 ms off the key). The key's own
  beats (librosa) lag the onsets we measure by a constant ~30-40 ms; it is not offset away.
  The tempo (121.5 BPM, autocorrelation) differs from the key's 123.05, but the key's own beats
  give 121.6 over 4- and 8-beat spans: 123.05 is its single-interval median, quantised to the
  librosa hop.

Models (SigLIP 2, SAM 2.1) are approved in `guardrails.toml` and load offline from
`make models`. Next for cut-outs: segment the USER's footage for linked cut-outs (roadmap 4).

## Rules

- Runs in sandboxed, network-isolated workers; no network imports.
- Frame sampling is for analysis only — never assemble a shot from frames of different videos.
- Unsupported or undetected things go into `warnings`; never guess a transition.
- Every stage has a metric in `studio/eval/`; `make eval` must pass before a change lands.
- Messages and logs carry counts and ids only, never file names or text content.
