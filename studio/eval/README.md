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
