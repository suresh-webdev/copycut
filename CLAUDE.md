COPY CUT - claude md

# CLAUDE.md — AuraShot (working name)

This file tells Claude Code how to build and work in this repository. Read it fully before making changes.

## 1. What we are building

**Problem:** People without editing skills can only make basic edits. They see cinematic, complex Reels but cannot recreate them.

**Product:** A user picks (or uploads) a reference Reel, uploads their own videos/photos, and the app recreates that edit with their footage — no editing knowledge needed. Users can make light changes in a simple in-app editor, and export to professional editors (DaVinci Resolve first, then Premiere Pro, Final Cut Pro) to go further.

**Build order (modules):**

- **Module A — Reel recreation + basic editor + export** ← build this first
- **Module B — Photo pose suggester + background suggester** ← after Module A works (spec in §12)

**The app is a helper, not a full NLE.** Never try to replace DaVinci/Premiere. Do the hard, tedious, skill-heavy parts automatically and hand off cleanly.

## 2. Non-negotiable principles

1. **The JSON project is the single source of truth.** Every edit — from a template, from AI, from a text command, from the editor UI — is a JSON project validated against `packages/schema`. AI never edits pixels; it reads and writes JSON. The renderer turns JSON + media into video. Exporters turn JSON into editor files.
2. **A template is a project with empty slots.** Same schema. No separate template format.
3. **Continuity rule (hard invariant).** Each video slot maps to exactly ONE source file and ONE continuous interval `{assetId, in, out}`. Never assemble a "continuous" shot from frames of different videos. Frame sampling is for analysis only. Split-screen regions may each hold a different continuous clip. Enforce in schema validation AND in tests.
4. **Template-first, AI-second.** Templates are first authored/verified by hand. Hand-made templates are both product content AND the answer key for measuring the AI reverse-engineering. The AI's job is narrowly defined: "produce this JSON."
5. **Quality over coverage.** Support a few editing style families perfectly rather than many badly. A template whose edits the renderer can't reproduce at full quality is not published. Unsupported effects are flagged, never silently approximated.
6. **Never force bad footage.** Score, warn, suggest a swap, or tell the user exactly what footage is missing. Users may override.
7. **Privacy and security are top priority** (§10). User media is the most sensitive data we hold. When in doubt, process on-device, upload less, keep it shorter, log nothing.
8. **Measure, don't assume.** Every AI component has an eval in `eval/` with numeric metrics. No claim of "works" without a passing eval.
9. **No custom foundation models.** Combine existing models + our own orchestration, matching and validation logic.

## 3. Architecture

```
apps/android        Kotlin + Jetpack Compose. Capture/import, on-device pre-analysis (proxies),
                    upload of selected segments, preview, guided editor, export download.
services/api        Python FastAPI. Auth, projects, jobs, signed URLs. The ONLY public entry point.
services/analyzer   Python. Reference Reel → measured analysis → template JSON (+ validation).
services/footage    Python. User footage → continuous segments + features → slot matching.
services/renderer   Node + Remotion. JSON project + media → MP4 (and transparent overlay layers).
services/exporter   Python + OpenTimelineIO. JSON project → FCPXML / Premiere XML / OTIO package.
services/assistant  Python. LLM layer: edit explanations, text commands → validated JSON operations.
packages/schema     JSON Schema for project/template + generated types (Pydantic, TypeScript, Kotlin).
templates/          Hand-made, verified templates (product content + answer keys).
eval/               Benchmarks, fixtures, metrics scripts (Himachal benchmark lives here).
infra/              Terraform / deployment config.
docs/               Architecture notes, ADRs, flowcharts.
```

**Runtime:**
- Async jobs via a queue (Cloud Tasks or Redis + RQ). API never does heavy work inline.
- Media processing workers run in **sandboxed containers with no outbound internet** (untrusted media files are parsed by FFmpeg — see §10).
- Storage: object storage (GCS) with short-lived signed URLs; Postgres for metadata.
- Models: **free, open-source models only — no paid or hosted model APIs.** Self-hosted, quantised where possible (e.g. SigLIP 2 / MobileCLIP for similarity, SAM 2 for cut-outs, PaddleOCR or Tesseract for text, MediaPipe for pose/detection, a Qwen-class model for the assistant). Small models run on device, heavy ones in the sandboxed workers. The LLM/VLM lives behind `services/assistant` only. Check the licence of each model's WEIGHTS for commercial use before integrating; every model is a dependency approved in `guardrails.toml`.

## 4. The project schema (packages/schema)

Versioned (`schemaVersion`). Changes require: schema update → regenerate types → migration for old projects → tests.

Core shape (illustrative — the JSON Schema file is authoritative):

```json
{
  "schemaVersion": "1.0",
  "id": "proj_123",
  "kind": "template | project",
  "meta": { "durationMs": 22000, "fps": 30, "width": 1080, "height": 1920, "styleFamily": "black-bg-strips" },
  "music": { "assetId": null, "bpm": 96, "beatsMs": [0, 625, 1250], "sections": [{ "name": "drop", "startMs": 9375 }] },
  "background": { "type": "solid", "color": "#000000" },
  "layers": [
    {
      "id": "region_1", "type": "video_region", "startMs": 0, "endMs": 3000,
      "geometry": { "keyframes": [{ "tMs": 0, "x": 0.1, "y": 0.2, "w": 0.35, "h": 0.6, "ease": "easeInOut" }] },
      "slot": {
        "slotId": "shot_01",
        "signature": {
          "refFrames": ["emb:ref/shot_01_start", "emb:ref/shot_01_mid", "emb:ref/shot_01_end"],
          "shotType": "wide", "subject": "scenery", "motion": { "type": "pan", "dir": "right", "speed": "slow" },
          "minContinuousMs": 3000, "colorMood": "cool", "pose": null
        },
        "source": null
      },
      "effects": [], "transitionIn": { "type": "fade", "durationMs": 300 }
    },
    {
      "id": "title_1", "type": "text", "startMs": 500, "endMs": 2500,
      "text": "HIMACHAL", "editable": true,
      "style": { "fontFamily": "Bebas Neue", "weight": 400, "sizeRel": 0.08, "color": "#FFFFFF", "letterSpacing": 0.2 },
      "animation": { "in": "fade_up", "out": "fade" }
    }
  ],
  "provenance": { "createdBy": "hand | analyzer | auto_style | user", "confidence": { "cuts": 0.98, "layout": 0.9, "text": 0.7 } },
  "warnings": [{ "code": "UNSUPPORTED_EFFECT", "layerId": "fx_3", "message": "Mask transition not supported; rendered as hard cut" }]
}
```

`source` when filled: `{ "assetId": "asset_9", "inMs": 41200, "outMs": 44200 }` — one asset, one continuous interval.

Times in ms + beat index where relevant (so templates can be re-timed to another song later). Geometry in relative units (0–1) so output resolution can change.

## 5. Module A pipelines

### 5.1 Reference Reel → template (services/analyzer)

Method: **analysis by synthesis** — hypothesize a parametric model per element, fit parameters to pixels, render, measure error, keep the best fit.

1. **Ingest:** probe with ffprobe; validate limits; normalize to working proxy (720p, CFR); extract audio.
2. **Layout:** detect background (e.g. near-black); find non-background rectangles per frame (contours + rect fit); track boxes over time; fit keyframe curves (linear / easeInOut) to box position/size.
3. **Cuts:** run shot detection (PySceneDetect, TransNetV2) **inside each region on the box-stabilized crop**, so layout animation is not mistaken for a footage cut.
4. **Transitions:** fit candidate models at each boundary; choose lowest residual. Fade: frame ≈ α·A + (1−α)·B. Zoom: scale fit. Wipe: moving edge. Else hard cut.
5. **Text:** PaddleOCR → words + boxes; color from pixels; size from box height; animation from box/opacity tracking; font = nearest match from a curated font set (render candidates, compare SSIM). Never claim exact font recovery.
6. **Audio:** librosa/Essentia beats, onsets, sections; store cut times in ms and beat index.
7. **Slot signatures:** embeddings (SigLIP 2) of start/mid/end frames, shot type, camera motion (optical flow), subject box, color stats, pose (MediaPipe) for people shots.
8. **Explanation:** `services/assistant` writes a human-readable shot-by-shot explanation **from the measured JSON only** (never from raw pixels).
9. **Validation:** re-render the template using the reference's own region content; compare with the original. Unsupported elements → `warnings`.
10. **Human review:** low-confidence fields are flagged for correction in an internal template tool before publishing.

### 5.2 User footage → recreated Reel (services/footage + renderer)

1. **On device:** user selects media. App generates low-res proxies, strips EXIF location, computes cheap scores (blur/exposure) and optional embeddings (MobileCLIP).
2. **Segments:** split each video into continuous shots; sample ~2 fps; compute per-frame embedding, quality (blur, exposure, shake), person/face boxes, pose; per-window camera motion.
3. **Candidates:** slide a window of each slot's length **within a single continuous shot**.
4. **Score** each slot × window: visual similarity to reference (start↔start, end↔end), motion match, crop fit (subject inside the slot's region), technical quality, color compatibility, pose match.
5. **Assign globally** with beam search over the whole Reel (penalties: repeated footage, color jumps, conflicting motion direction). Not per-slot greedy.
6. **Refine cut points** so action peaks land on beats.
7. **Outcomes per slot:** good match → use · usable with adjustments (crop, stabilize, light color match) → use + note · insufficient → plain-language request for the needed footage (user can override).
8. **Upload** only the selected source intervals (with small handles) in original quality.
9. **Render** (services/renderer): HDR → SDR tone-map with FFmpeg first; render from originals; encode once at high quality.

### 5.3 Basic editor (Android, guided)

All actions are JSON operations shared with text commands and the API:
`swap_source`, `slide_interval` (move in/out within the same asset — continuity kept), `snap_to_beat`, `edit_text`, `set_color_strength`, `reorder_slots`, `remove_slot`, `add_clip`, `use_template_section`, `set_music`, `set_transition`.
Every operation is validated server-side (asset exists, interval inside asset duration, continuity rule) and is undoable. Preview = low-res render.

### 5.4 Text commands (services/assistant)

LLM with function calling converts user instructions ("use 10–20 s from file 1, then the sunset clip, add 'GOA' at the start") into the operations above. It never writes raw JSON directly; operations are validated, previewed, undoable. Ambiguity → ask the user. English first; Indian languages later via the same layer.

### 5.5 Auto / Style mode (no template)

User picks footage + music + a style (Cinematic, Energetic, Calm, Vlog). Style = recipe derived from template families (pacing, transitions allowed, color look, text style, layout family). Generate a project JSON (wide opening → details → people → closing; cuts on beats), then the same matcher/renderer. Offer 2–3 variants.

### 5.6 Export (services/exporter)

Package (zip):
1. Timeline: FCPXML (Resolve, Final Cut) / Final Cut Pro 7 XML (Premiere) / OTIO — built via OpenTimelineIO. Real cuts, in/out, tracks, supported transforms, cross-dissolves, beat markers.
2. Non-transferable graphics (animated text, strips, effects) pre-rendered as transparent overlays (ProRes 4444 with alpha) on top tracks.
3. Text content file for retyping in the target editor.
4. `media/` with originals, relative paths.
5. Master JSON + finished MP4 reference.
Test every export by importing into DaVinci Resolve (free) — fixtures in `eval/export/`.

## 6. Quality bar (render/export)

- Originals only for final render; proxies only for analysis/preview.
- Decode once, encode once; no intermediate lossy files.
- Detect HDR (HLG/PQ, 10-bit) and tone-map correctly to SDR BT.709.
- High-quality scaling (Lanczos); never upscale > 1.25× without a user-facing warning.
- Constant frame rate; frame-exact cuts.
- Output presets: vertical 1080×1920 (Reels/Shorts), landscape 1920×1080 (YouTube), square
  1080×1080, and portrait 1080×1350. H.264 High (or HEVC), high bitrate, BT.709 tags,
  faststart.
- Text: Noto font families for Indic scripts; correct shaping (no broken conjuncts).
- Color matching is subtle; protect skin tones.

## 7. Evaluation (eval/)

Every AI component ships with an eval and a threshold. CI fails if a metric regresses.

| Component | Metrics |
|---|---|
| Cut detection | % cuts within ±1 frame; false cut rate |
| Layout | Region IoU over time; keyframe error |
| Text | Text box IoU; OCR exact match; font top-3 match |
| Transitions | Type accuracy vs hand-labelled |
| Reconstruction | SSIM/LPIPS vs original (diagnostic only — pixel similarity does not prove structure) |
| Footage matching | Top-3 hit rate vs human-picked best segment (3–5 footage sets per template) |
| Export | Imports without errors in Resolve; clip count/timing identical |

**Benchmark #1:** the ~22 s cinematic Himachal Reel (black background, animated strips, multiple regions, recurring "HIMACHAL" title, music-synced). Hand-made template in `templates/himachal_v1.json` is the answer key.

## 8. Phases and "done" criteria

| Phase | Build | Done when |
|---|---|---|
| 0 | Schema + Remotion renderer; hand-made Himachal template | Renders with new footage at the quality bar; looks cinematic on a phone |
| 1 | Footage analyzer + matcher | Top-3 hit rate meets target on test footage sets |
| 2 | Export package | Imports cleanly into Resolve, then Premiere |
| 3 | Android app: import, upload, preview, guided editor | 10 testers finish a Reel without help |
| 4 | Reference analyzer for the black-bg/strips/text family + validation | Cut ±1 frame ≥ target; layout IoU ≥ target |
| 5 | Edit explanation + text commands | Commands produce valid operations in eval set |
| 6 | Auto/Style mode, more style families | Variants rated ≥ baseline by testers |
| 7 | Module B (§12) | — |

Targets are set per eval after the first baseline run; record them in `eval/THRESHOLDS.md`.

## 9. Engineering conventions

- Python 3.12, FastAPI, Pydantic v2 (types generated from schema), `ruff` + `mypy --strict`, `pytest`.
- Node 20+/TypeScript strict for renderer; Remotion compositions are pure functions of the project JSON.
- Kotlin + Compose, MVVM, Coroutines/Flow; CameraX/Media3 where relevant.
- Small PRs, one concern each. Tests with every change. ADRs in `docs/adr/` for architectural decisions.
- Never hard-code model names, thresholds or weights — config files with comments.
- Every job is idempotent and resumable; every external call has timeouts and retries.
- Commands include `make schema`, `make test`, `make eval`, `make render FIXTURE=himachal`,
  and `make render-project PROJECT=<json> MEDIA=<dir>` for the delivery-quality MP4. The
  editor-package `make export FIXTURE=himachal` remains phase 2.

## 10. Privacy and security (mandatory)

**Data minimization**
- Analyze on-device whenever possible; upload low-res proxies only when server analysis is needed; upload originals only for the selected intervals.
- Strip EXIF/GPS and device metadata before any upload.
- User media is never sent to a third-party AI service: models are self-hosted. Even so, give an LLM/VLM the minimum frames; never whole user videos.

**Storage and retention**
- Encryption in transit (TLS 1.2+) and at rest; private buckets only; per-user path isolation; signed URLs ≤ 15 min.
- User media and derived data (embeddings, frames, proxies) auto-delete after a short retention window (default 7 days after export) — configurable, documented.
- "Delete my data" deletes everything (media, derived data, projects) and is verifiable; deletion jobs are tested.
- **No training on user media.** Ever, unless a future, separate, explicit opt-in exists. Default is off.

**Faces and people**
- Face/person detection only for quality and framing; no face recognition, identification, or face embeddings stored. Detection results are ephemeral.

**Access control**
- Authentication on every API call; authorization checks owner on every resource (test for IDOR).
- Least-privilege service accounts per service; workers cannot reach the public internet.
- Secrets in Secret Manager only; never in the app binary or repo. App Check / Play Integrity on the API.

**Untrusted media**
- All uploaded files are untrusted: validate container/codec/size/duration with ffprobe first; enforce limits; process in sandboxed, network-isolated workers with resource limits; keep FFmpeg and decoders patched.

**Logging and monitoring**
- No media, filenames, text content, or PII in logs — IDs only. Audit log for data access and deletion.
- Dependency + container scanning and SAST in CI; rate limiting on the API.

**Third parties and compliance**
- No paid or hosted AI providers. Open-source models only, each with a licence that allows commercial use (verify code AND weights before integrating).
- Comply with India's Digital Personal Data Protection Act 2023 and its Rules (consent notice, purpose limitation, grievance contact, parental consent for minors) — verify current obligations before launch. Fill the Play Store Data safety form accurately.

## 11. Things NOT to do

- Do not train a custom foundation model.
- Do not stitch frames from different videos into one shot.
- Do not scrape Pinterest, Instagram or other sites for images or Reels; do not redistribute creators' clips or music.
- Do not ship a template with unsupported edits silently approximated.
- Do not build a full timeline NLE before the guided editor proves insufficient.
- Do not log, cache, or keep user media longer than the retention policy.

## 12. Module B — Photo pose suggester + background suggester (later)

Goal: at a location, suggest where to stand (background) and how to pose, with live overlays. Offline-first.

- **On-device only for camera frames.** Live scans never leave the phone.
- **Background suggester:** on-device scene understanding (MobileCLIP zero-shot / ML Kit labeling) + segmentation (MediaPipe) → score candidate framings: clean background, horizon level, leading lines, light direction/backlight, clutter, subject-background separation; show "stand here / point the phone here" guidance.
- **Pose library:** curated from **licensed or self-produced** photos only (own shoots, licensed stock, user-contributed with explicit consent). Store normalized pose skeletons, silhouettes and tags (scene type, people count, mood) — not third-party source images. Pinterest/online images may inspire the curation team, but are not scraped or stored.
- **Recommendation:** scene tags + people count + mood → ranked poses; live skeleton overlay + match score (MediaPipe Pose).
- Same privacy rules (§10) apply; user photos are processed on-device by default.

## 13. Keeping the codebase lean (rules for AI agents and humans)

The product must stay small, secure and private. AI assistants tend to over-build; these rules win over "being helpful". Mechanical rules are enforced by `make guardrails` (config: `guardrails.toml`), the git pre-commit hook and a Claude Code Stop hook. There is no CI pipeline yet; GitHub Actions only runs `release.yml` for versioning.

**Build only what the task needs**
- Smallest change that solves the asked task. No speculative code: no stubs, config keys, abstractions, flags or files for future phases until that phase starts.
- No wrappers/interfaces with one implementation, no "utils" dumping grounds, no commented-out code, no TODO without a phase (`TODO(phase-N)`).
- Prefer editing an existing file to adding one. Delete dead code you find. Don't touch unrelated files.
- Never add root files (notes, summaries, plans, reports) — explain in the chat/PR instead.
- Comments say *why*, not what. No docstrings that restate the signature.

**Ask the user first** (Claude Code is configured to prompt for these)
- Any new dependency: justify why stdlib or an existing dependency can't do it, then add it to `guardrails.toml` with a reason and scope.
- A new service, package, app or top-level directory (needs an ADR).
- Schema changes, anything touching auth, limits, retention, logging of user data, or AI-provider calls.
- Loosening any guardrail, lint rule, test, limit or security check.

**Security and privacy are never traded for convenience**
- Never weaken validation, auth, limits or a test to make something pass — fix the cause.
- Media workers and shared packages have no network access; only `services/assistant` may import AI SDKs; the renderer stays pure (no network, clock, randomness, storage).
- Logs carry IDs only. Never log media, filenames, paths, text content, tokens or PII.
- Never read, print or commit secrets (`.env`, keys, service-account files). Never commit media.

**No cloud writes from AI assistants**
- Never create, update or publish anything in Claude's cloud or connected services: no claude.ai Artifacts or pages, no Claude Docs, no cloud/project memory, no Google Drive, Confluence, Jira or other connector writes.
- Explanations go in the chat reply; reference material that's worth keeping goes in this repo as markdown (`docs/` or the folder's `CLAUDE.md`).
- Reading a link the user shares is fine; writing or sharing anything outside this repo needs the user's explicit request each time.

**Commits:** follow `COMMIT_CONVENTIONS.md` (Conventional Commits; the type sets the version). Never tag or bump versions by hand.

**Before finishing:** `make check` and `make guardrails` pass; report in one or two lines what was added and why, and anything skipped.
