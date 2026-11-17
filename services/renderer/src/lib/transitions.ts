import type { Transition, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import { msToFrame } from "./time";

// Motion transitions seen on full-frame Reels (v2: zoom blur, v4: grid reveal, v5: star wipe,
// glitch, white flash). Pure functions of (layer, frame): the renderer stays deterministic.

export const MOTION_TRANSITIONS = new Set(["zoom_blur", "glitch", "flash", "shape_wipe", "grid_reveal"]);

/** How a layer looks at `frame` (relative to its start) because of its in/out transitions. */
export interface TransitionLook {
  scale: number; // around the box centre
  blurPx: number;
  flash: number; // white overlay opacity
  clipPath?: string; // in the box's own pixels
  slices?: { top: number; bottom: number; dx: number }[]; // glitch: box-relative bands, dx in px
}

const IDENTITY: TransitionLook = { scale: 1, blurPx: 0, flash: 0 };

/** Progress 0..1 of each phase, or null outside it. In: 0 at the layer start → 1. Out: 0 → 1
 * at the layer end. */
function phases(layer: VideoRegionLayer, frame: number, fps: number, total: number) {
  const span = (t?: Transition) => (t && MOTION_TRANSITIONS.has(t.type) ? Math.max(1, msToFrame(t.durationMs ?? 0, fps)) : 0);
  const inLen = span(layer.transitionIn);
  const outLen = span(layer.transitionOut);
  const pin = inLen && frame < inLen ? frame / inLen : null;
  const pout = outLen && frame >= total - outLen ? (frame - (total - outLen) + 1) / outLen : null;
  return { pin, pout };
}

/** Star polygon (5 points) or circle covering `r` of the box diagonal, as a clip-path. */
export function shapeClip(shape: "star" | "circle", r: number, w: number, h: number): string {
  const cx = w / 2;
  const cy = h / 2;
  const outer = r * Math.hypot(w, h); // r = 1 covers the box from the centre with any shape
  if (shape === "circle") return `circle(${(outer / 2).toFixed(1)}px at ${cx}px ${cy}px)`;
  const pts: string[] = [];
  for (let i = 0; i < 10; i++) {
    const rad = i % 2 === 0 ? outer : outer * 0.45; // the star's inner points
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    pts.push(`${(cx + rad * Math.cos(a)).toFixed(1)}px ${(cy + rad * Math.sin(a)).toFixed(1)}px`);
  }
  return `polygon(${pts.join(", ")})`;
}

/** The tiles shown at progress p (0..1) of a grid reveal, as a clip-path of rectangles. */
export function gridClip(t: Transition, p: number, w: number, h: number): string {
  const cols = t.cols ?? 1;
  const rows = t.rows ?? 1;
  const order = t.order ?? [];
  const shown = Math.min(order.length, Math.floor(p * order.length) + 1);
  const tw = w / cols;
  const th = h / rows;
  const rects = order.slice(0, shown).map((k) => {
    const x = (k % cols) * tw;
    const y = Math.floor(k / cols) * th;
    return `M${x.toFixed(1)} ${y.toFixed(1)}h${tw.toFixed(1)}v${th.toFixed(1)}h${(-tw).toFixed(1)}z`;
  });
  return `path('${rects.join(" ")}')`;
}

/** Deterministic 0..1 from integers (no randomness in the renderer). */
export function hash01(...n: number[]): number {
  let x = 2166136261;
  for (const v of n) x = Math.imul(x ^ (v | 0), 16777619);
  return ((x >>> 0) % 10007) / 10007;
}

function seed(id: string): number {
  let s = 0;
  for (let i = 0; i < id.length; i++) s = (s * 31 + id.charCodeAt(i)) | 0;
  return s;
}

export function transitionLook(layer: VideoRegionLayer, frame: number, fps: number, total: number, w: number, h: number): TransitionLook {
  const { pin, pout } = phases(layer, frame, fps, total);
  const look: TransitionLook = { ...IDENTITY };
  const apply = (t: Transition, strength: number, opening: number) => {
    // strength: 1 at the cut, 0 away from it; opening: how far an incoming reveal has got
    if (t.type === "zoom_blur") {
      look.scale *= 1 + 0.25 * strength;
      look.blurPx += 14 * strength;
    } else if (t.type === "flash") {
      look.flash = Math.max(look.flash, strength);
    } else if (t.type === "shape_wipe") {
      look.clipPath = shapeClip(t.shape ?? "circle", opening, w, h);
    } else if (t.type === "grid_reveal") {
      look.clipPath = gridClip(t, 1 - strength, w, h);
    } else if (t.type === "glitch" && strength > 0) {
      const s = seed(layer.id);
      look.slices = Array.from({ length: 6 }, (_, i) => ({
        top: i / 6,
        bottom: (i + 1) / 6,
        dx: (hash01(s, frame, i) - 0.5) * 0.16 * w * strength,
      }));
    }
  };
  if (pin !== null && layer.transitionIn) apply(layer.transitionIn, 1 - pin, pin);
  if (pout !== null && layer.transitionOut) {
    // a shape or grid OUT closes the outgoing clip: its opening shrinks to nothing at the end
    const t = layer.transitionOut;
    if (t.type === "grid_reveal" || t.type === "shape_wipe") apply(t, pout, 1 - pout);
    else apply(t, pout, 1);
  }
  return look;
}
