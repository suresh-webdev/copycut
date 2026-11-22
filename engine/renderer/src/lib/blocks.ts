import type { Clip, Slices, TrackKey, Tracks } from "../../../../packages/schema/ts/project";
import { applyEase } from "./geometry";
import { FRAME_MS_SLACK } from "./time";
import { hash01, shapeClip, tilesClip } from "./shapes";

// ADR 0003: per-property keyframe tracks and the clip / slices / blend blocks, drawn the same
// way for every layer type. Pure functions of (layer, time): the renderer stays deterministic.
// Neutral values MUST match NEUTRAL in packages/schema/python/src/copycut_schema/presets.py.
export const NEUTRAL: Record<keyof Tracks, number> = {
  x: 0, y: 0, scale: 1, rotate: 0, anchorX: 0.5, anchorY: 0.5, opacity: 1, blur: 0,
  brightness: 1, contrast: 1, saturate: 1, hue: 0, invert: 0, sepia: 0, grayscale: 0,
  clipProgress: 1, sliceAmount: 0, motionSmear: 0, radialSmear: 0, smearAngle: 0, edgeStreak: 0,
};

/** A track's value at `tMs` (layer time); the neutral value when there is no track. Before the
 * first and after the last key the track holds that key's value. */
export function trackValue(keys: TrackKey[] | undefined, tMs: number, neutral: number): number {
  if (!keys || keys.length === 0) return neutral;
  const first = keys[0]!;
  if (tMs <= first.tMs) return first.v;
  for (let i = 0; i < keys.length - 1; i++) {
    const a = keys[i]!;
    const b = keys[i + 1]!;
    if (tMs < b.tMs) return a.v + (b.v - a.v) * applyEase(a.ease, (tMs - a.tMs) / (b.tMs - a.tMs));
  }
  return keys[keys.length - 1]!.v;
}

export interface BlockLook {
  edgeStreak?: number;
  opacity: number;
  transform?: string;
  transformOrigin?: string;
  filter?: string;
  clipPath?: string;
  smear?: { dx: number; dy: number };
  radialSmear?: { amount: number; origin: string };
  slices?: { top: number; bottom: number; dx: number }[];
}

interface Blocked {
  id: string;
  tracks?: Tracks;
  clip?: Clip;
  slices?: Slices;
}

const HIDDEN = "polygon(0 0, 0 0, 0 0)";

/** Intersect the moving diagonal with the frame, then mirror it for the starting corner. */
function diagonalClip(p: number, dir: "topLeft" | "topRight" | "bottomLeft" | "bottomRight"): string {
  const reach = 2 * p;
  const points: [number, number][] = reach <= 1
    ? [[0, 0], [reach, 0], [0, reach]]
    : [[0, 0], [1, 0], [1, reach - 1], [reach - 1, 1], [0, 1]];
  const flipX = dir.endsWith("Right");
  const flipY = dir.startsWith("bottom");
  const coords = points.map(([x, y]) =>
    `${((flipX ? 1 - x : x) * 100).toFixed(3)}% ${((flipY ? 1 - y : y) * 100).toFixed(3)}%`);
  return `polygon(${coords.join(", ")})`;
}

/** CSS clip-path of `clip` opened to `p` (0 hidden, 1 fully shown) over a w x h box. */
export function clipAt(clip: Clip, p: number, w: number, h: number): string | undefined {
  if (p >= 1) return undefined;
  if (clip.shape === "tiles") {
    // the first tile shows on the reveal's first frame (the analyzer measures a reveal from the
    // frame its first tile switches), all of them at 1
    return tilesClip(clip.cols ?? 1, clip.rows ?? 1, clip.order ?? [], Math.max(0, p), w, h);
  }
  if (p <= 0) return HIDDEN;
  const cx = (clip.cx ?? 0.5) * w;
  const cy = (clip.cy ?? 0.5) * h;
  const gone = ((1 - p) * 100).toFixed(3);
  const half = ((1 - p) * 50).toFixed(3);
  switch (clip.shape) {
    case "rect": {
      const dir = clip.dir ?? "center";
      switch (dir) {
        case "left": return `inset(0 ${gone}% 0 0)`; // opens from the left edge
        case "right": return `inset(0 0 0 ${gone}%)`;
        case "up": return `inset(${gone}% 0 0 0)`; // opens upward from the bottom
        case "down": return `inset(0 0 ${gone}% 0)`;
        case "topLeft":
        case "topRight":
        case "bottomLeft":
        case "bottomRight": return diagonalClip(p, dir);
        case "center": return `inset(${half}% ${half}%)`;
      }
      return undefined;
    }
    case "roundRect":
      return `inset(${half}% ${half}% round ${((clip.radius ?? 0.1) * Math.min(w, h)).toFixed(1)}px)`;
    case "ellipse":
      return shapeClip("circle", p, w, h, cx, cy);
    case "star":
      return shapeClip("star", p, w, h, cx, cy);
    case "polygon": {
      const pts = (clip.points ?? []).map(([x, y]) => `${(cx + (x! * w - cx) * p).toFixed(1)}px ${(cy + (y! * h - cy) * p).toFixed(1)}px`);
      return `polygon(${pts.join(", ")})`;
    }
    case "path":
      return undefined; // refused as unsupported (support.ts) until drawn
  }
}

function seedOf(id: string): number {
  let s = 0;
  for (let i = 0; i < id.length; i++) s = (s * 31 + id.charCodeAt(i)) | 0;
  return s;
}

/** Everything the layer's blocks do at `tMs` (layer time) / `frame`, over a w x h box in an
 * outW x outH output. */
export function blockLook(layer: Blocked, tMs: number, frame: number, w: number, h: number, outW: number, outH: number): BlockLook {
  const t = layer.tracks ?? {};
  // Stored times are whole ms rounded half up per frame (frame 2 at 30 fps = 67 ms), frames are
  // exact (66.67 ms): two roundings differ by at most 1 ms, so a hold ending on a frame's ms
  // would otherwise cover that frame too (seen as one frame too many on v2's negatives).
  const at = tMs + FRAME_MS_SLACK;
  const v = (k: keyof Tracks) => trackValue(t[k], at, NEUTRAL[k]);
  const look: BlockLook = { opacity: v("opacity") };
  const [x, y, scale, rotate] = [v("x"), v("y"), v("scale"), v("rotate")];
  if (x !== 0 || y !== 0 || scale !== 1 || rotate !== 0) {
    look.transform = `translate(${(x * outW).toFixed(2)}px, ${(y * outH).toFixed(2)}px) rotate(${rotate.toFixed(3)}deg) scale(${scale.toFixed(5)})`;
    look.transformOrigin = `${(v("anchorX") * 100).toFixed(3)}% ${(v("anchorY") * 100).toFixed(3)}%`;
  }
  const filters: string[] = [];
  const edgeStreak = v("edgeStreak");
  if (edgeStreak > 0) look.edgeStreak = edgeStreak * outH / 1080;
  const length = v("motionSmear") * outH / 1080;
  if (length > 0) {
    const angle = v("smearAngle") * Math.PI / 180;
    look.smear = { dx: length * Math.cos(angle), dy: length * Math.sin(angle) };
  }
  const radial = v("radialSmear");
  if (radial > 0) {
    look.radialSmear = { amount: radial, origin: `${v("anchorX") * 100}% ${v("anchorY") * 100}%` };
  }
  const blur = v("blur");
  if (blur > 0) filters.push(`blur(${((blur * outH) / 1080).toFixed(2)}px)`);
  for (const [k, css] of [["brightness", "brightness"], ["contrast", "contrast"], ["saturate", "saturate"]] as const) {
    if (v(k) !== 1) filters.push(`${css}(${v(k).toFixed(4)})`);
  }
  if (v("hue") !== 0) filters.push(`hue-rotate(${v("hue").toFixed(2)}deg)`);
  for (const k of ["invert", "sepia", "grayscale"] as const) if (v(k) !== 0) filters.push(`${k}(${v(k).toFixed(4)})`);
  if (filters.length) look.filter = filters.join(" ");
  if (layer.clip) look.clipPath = clipAt(layer.clip, v("clipProgress"), w, h);
  const amount = v("sliceAmount");
  if (layer.slices && amount > 0) {
    const n = layer.slices.count;
    const s = layer.slices.seed ^ seedOf(layer.id);
    look.slices = Array.from({ length: n }, (_, i) => ({
      top: i / n,
      bottom: (i + 1) / n,
      dx: (hash01(s, frame, i) - 0.5) * 0.16 * w * amount,
    }));
  }
  return look;
}
