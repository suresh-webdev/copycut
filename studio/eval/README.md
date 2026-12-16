# studio/eval/

Benchmarks, fixtures and metric scripts. No component is "working" without a passing eval here.

```
copycut_eval/   metric implementations (cuts.py implemented; layout, text, transitions, matching TBD)
fixtures/        benchmark inputs — NOT committed if they contain media; see below
export/          Resolve/Premiere import fixtures and expected clip lists
THRESHOLDS.md    targets, set after the first baseline run
```

**Benchmark #1 — Himachal Reel (~22 s).** Answer key: `templates/himachal_v1.json`
(measured frame by frame against the reference; see `templates/CLAUDE.md` for how to read it).

**Media in fixtures.** Use only footage we own or have licensed. Never commit creators' clips or
music scraped from Instagram/Pinterest (CLAUDE.md §11). Large media lives in a private bucket;
`fixtures/*.manifest.json` lists object ids + checksums.

## Compound-rise diagnostics

Run the standalone evaluator from the repository root:

```sh
.venv/bin/python -m copycut_eval.reference_rises templates/videos/v24.mp4 templates/videos/v33.mp4
```

This opt-in diagnostic reads finished MP4s with FFmpeg; it does not use the
authored timeline, change a template, or enable effects in the app. It reports
30 fps proxy frames. V24 relief should give start/cut/settled frames 178/184/188;
the train lead at 325/331/335 is flagged without approving its weak motion fit.
V33 should give motion start 125, blend start 133, and settle 138.

These timings were checked against rendered experiments with replacement footage.
Neither an arbitrary moving edge nor a weak translation fit is sufficient to
generate a clean subject cutout. Keep the existing fallback when the fit is weak.
