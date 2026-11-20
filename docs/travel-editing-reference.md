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

Start with the opening and its reveal. Compare the same Bali export after linking that transition correctly and checking candidate framing on both sides. Keep the existing render as the control.
