# CopyCut

Pick a reference Reel, add your own footage, get the same cinematic edit — then tweak it in a
simple editor or export to DaVinci Resolve / Premiere / Final Cut. See [CLAUDE.md](claude.md)
for the full product and engineering spec.
Video editing only; photo features live in the separate AuraShot repo.

## Architecture

See the [high-level design and travel quality plan](docs/high-level-design.md).

## Layout

```
apps/android        Kotlin + Compose app (guided editor against the local API)
server/api        FastAPI — the only public entry point
studio/analyzer   Reference Reel → template JSON           (works on the black-background family)
engine/footage    User footage → slot matching             (baseline matcher, no eval yet)
engine/renderer   Remotion: project JSON + media → MP4     (regions, keyframes, masks, text, fades)
engine/exporter   OTIO → FCPXML / Premiere XML             (frame-exact timecode implemented)
engine/assistant  LLM layer: explanations, text commands   (config only)
packages/schema     JSON Schema + generated Pydantic/TS types + validators (continuity rule)
packages/media      ffprobe gate + limits for untrusted media
templates/          Hand-made templates (product content + eval answer keys)
studio/eval/               Metrics, fixtures, thresholds
infra/              Terraform (skeleton)
docs/adr/           Architecture decisions
```

## Quick start

Requires Python 3.12, Node 20+, ffmpeg.

```bash
make setup        # .venv + editable installs + renderer npm deps
make check        # ruff, mypy --strict, tsc, pytest, vitest
make still        # render frame 300 of the Himachal template → build/himachal-300.png
make api          # local API on :8000 with dev auth (Authorization: Bearer dev:<user_id>)
make recreate     # rebuild the reference Reel from its template and score it → build/recreate/
make editor       # local guided editor with live preview → http://127.0.0.1:8000/dev/editor
make analyze REEL=<file>      # turn a Reel into a template automatically → build/analyze/
make eval                     # score the analyzer against the hand-made Himachal key
make match FOOTAGE=<folder>   # fill the template from your own videos and render → build/match/
make schema       # after editing packages/schema/project.schema.json
```

## Status — Phase 0

- [x] Project schema v1.0 + validators (continuity rule enforced and tested)
- [x] Remotion renderer for the black-bg-strips family (template preview with empty slots)
- [x] Himachal template measured against the reference Reel (`make recreate`: title and cut-outs rebuilt from layers, SSIM mean 0.994 vs the original)
- [ ] Fonts bundled in the renderer (title font, Noto for Indic scripts) — today only installed fonts render
- [ ] Render with real footage at the quality bar (HDR → SDR tone-map step in workers)
