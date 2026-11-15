# services/analyzer — reference Reel → template JSON

Method: analysis by synthesis (root CLAUDE.md §5.1). Output is a template that must pass
`aurashot_schema.validate_project`, with `provenance.createdBy = "analyzer"`, per-field
confidence, and `warnings` for anything it could not model.

## Status

Only step 1 exists: `src/aurashot_analyzer/ingest.py` (probe + limits via `aurashot_media`,
ffmpeg argv for the 720p CFR proxy and the mono 22.05 kHz WAV). Planned modules are listed in
`src/aurashot_analyzer/__init__.py`. Models and thresholds live in `config.toml`, never in code.

## What a correct result looks like

The hand-made key `templates/himachal_v1.json` is the target for Benchmark #1, and
`templates/authoring/himachal_v1.py` documents how each number was measured. Techniques that
worked there and should become the automated stages:

- **Layout**: rows/columns where most pixels are above the background luma give the band box
  per frame. Dark footage shifts the detected edge, so fit a model over time instead of trusting
  single frames.
- **Mask vs resize**: track features inside a clip while its box changes size. Zero zoom means
  the box is a clip window (`mask`), not a `geometry` resize.
- **Cuts**: mean absolute frame difference inside the region only. The intro has per-strip
  cuts (a new strip covering part of the band), so detect per region, not full frame.
- **Text**: threshold glyphs where the background is black; ink boxes give position, cap height
  gives size, gaps between glyphs give letter spacing. Font match is approximate — say so.
- **Audio**: librosa beats/onsets. Do not assume one regular grid, and expect cuts to lead
  the detected beats by a few frames.
- **Cut-outs**: a subject that persists across a background cut is a mask effect the schema
  cannot express → `UNSUPPORTED_EFFECT` warning, not a guessed transition.

## Rules

- Runs in sandboxed, network-isolated workers; no network imports.
- Frame sampling is for analysis only — never assemble a shot from frames of different videos.
- The explanation text comes from `services/assistant`, from the measured JSON only.
- Every stage ships with a metric in `eval/` and a threshold in `eval/THRESHOLDS.md`.
