# services/renderer — project JSON + media → MP4 (Node + Remotion)

Compositions are **pure functions of the project JSON**: no network calls, clock, randomness,
storage or console output in `src/` (enforced by the repo guardrails).

## Files

| Path | Role |
|---|---|
| `src/Root.tsx` | Registers the `Project` composition; reads size/fps/duration from `meta`; refuses to render undeclared unsupported features. |
| `src/ProjectComposition.tsx` | Sorts layers by `zIndex`, wraps each in a `<Sequence>` from `startMs`/`endMs`. |
| `src/layers/VideoRegion.tsx` | Video slot: geometry box, optional mask clip, fades, empty-slot placeholder. |
| `src/layers/TextLayer.tsx` | Text layer and its in/out animations. |
| `src/lib/geometry.ts` | `boxAt` (keyframe interpolation + easing), `clipInset` (mask → CSS clip-path). |
| `src/lib/scramble.ts` | Deterministic "scramble" text decode (hash based, no `Math.random`). |
| `src/lib/time.ts` | `msToFrame`, round half up. MUST match `services/exporter/timecode.py`. |
| `src/lib/support.ts` | What the renderer supports; anything else must be declared in `warnings`. |
| `src/lib/lib.test.ts` | Vitest unit tests (uses `templates/himachal_v1.json`). |

Types come from `packages/schema/ts/project.ts` (generated — never edit; run `make schema`).

## Commands

```
npm run typecheck        npm test
make still FRAME=300     # one frame of the Himachal template → build/
make render              # full MP4 → build/himachal.mp4
npx remotion render src/index.ts Project out.mp4 --props=props.json   # props = {"project": {...}}
```

## Behaviour to keep in mind

- A slot with `source: null` (a template) renders a dashed placeholder with its `slotId`.
- Asset `uri` must be an http(s) URL Remotion can fetch; local files need a local server.
- `geometry` places the footage box with `object-fit`; `mask` only clips it. Do not implement
  a reveal by resizing the box — cover-fit would rescale the footage.
- `slot.source.crop` is in the schema but NOT implemented here yet.
- Supported transitions: `cut`, `fade`, `dip_to_black`. No effects are supported yet.
- Curated fonts are not loaded yet (TODO in `TextLayer.tsx`); text falls back to Noto Sans.
- Adding a schema feature: implement it here AND add a test, or list it in `support.ts` so it
  must be declared as `UNSUPPORTED_EFFECT`.
- Quality bar for final renders is root CLAUDE.md §6 (originals only, tone-map HDR first,
  encode once).
