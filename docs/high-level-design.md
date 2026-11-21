# Copycut high-level design

Copycut turns a user's travel footage into an editable reel. A beginner can choose a template, add clips, and export. An editor can refine the project in the app or take an editable timeline into a desktop editor.

```mermaid
flowchart LR
    subgraph Studio["Template studio"]
        Ref["Reference travel edit"] --> Analyzer["Analyze cuts, layout, text and effects"]
        Analyzer --> Verify["Verify template and render fidelity"]
        Verify --> Library["Verified template library"]
    end

    subgraph App["Android app"]
        Choose["Choose template"]
        Footage["Local footage"]
        Profile["Create footage profiles"]
        Edit["Preview and optional editing"]
        MP4["MP4 export"]
        Footage --> Profile
        Edit --> MP4
        Footage --> Edit
    end

    Library --> Choose
    Choose --> Match["Matcher selects windows and fills slots"]
    Profile --> Match
    Match --> Project["Validated project JSON"]
    Project --> Edit
    Project -.-> Grade["Separate grading pipeline"]
    Grade -.-> Edit
    Project --> Package["Editable timeline and media export"]

    Ref --> Eval["Studio evaluation"]
    Project --> Eval
    MP4 --> Eval
    Eval --> Verify
```

The project JSON carries timing, layer geometry, effects, and the source interval for each slot. The Android flow keeps source footage local and can send footage profiles to the matcher. The development API also supports temporary proxy-analysis and render jobs. The Remotion renderer provides a desktop rendering path. The grading tool currently runs as a separate step. The evaluation loop runs in the studio on fixtures and development exports.

## Travel quality plan

The [quality benchmark and implementation plan](copycut-quality-benchmark.md) records the tools, baseline checks, and rollout order.

1. Use **Travel Cinematic** to evaluate the full edit. Inspect the opening hook, sequence of shot roles, pacing, and final payoff.
2. Use **Italy, Europa, Forest, and Ryan Yuen's hike** to study adjacent cuts and grading. Use the same footage for the control and candidate exports.
3. Check that analysis can capture key transitions and layer timing. Score replacement clips by how they work across a cut, including detail-to-wide reveals and deliberate holds. Check color consistency across adjacent shots while preserving the light of the scene.
4. Compare first exports with the same template and independent footage. Record weak and missing matches and unsupported effects, then review the videos for whether a beginner could post them as-is.

### Test the edit on independent footage

The [travel editing reference](travel-editing-reference.md) records the editorial observations and how to test them across footage sets.

Use the finished reference to identify the intended effect and the moment it should land. Use a separate camera roll to test the full path through analysis, matching, grading, and rendering. The same-reference reconstruction remains a renderer diagnostic. Judge transfer on the exported video.

| Reference moment | What the analyzer should capture | What the export must demonstrate |
|---|---|---|
| Title emerges from behind a landmark | The foreground occluder, title placement, layer order, and reveal timing | A suitable foreground object in the replacement shot occludes the title. The title becomes readable on cue, the mask follows the object, and the edges stay stable. |
| Close-up gives way to a destination reveal | The setup, direction of attention, cut timing, and wide payoff | The incoming shot pays off the setup. The cut preserves the effect with a different person, object, or destination. |
| A graded sequence moves through changing light | The progression and palette across adjacent shots | The replacement footage has a coherent grade and retains intentional changes such as daylight to sunset. |

For each effect, record whether it was recognized, whether the selected footage supported it, and whether it survived in the rendered export. Use a camera roll with a suitable shot and a second roll without one. On the second roll, review the actual fallback and whether the exported edit still makes sense. Score render defects separately from the editorial result and compare whole reels with the same input footage when changing the matcher.
