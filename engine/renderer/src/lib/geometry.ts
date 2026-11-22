import type { Ease, Keyframe } from "../../../../packages/schema/ts/project";
import { FRAME_MS_SLACK } from "./time";

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
  opacity: number;
}

// The ease on keyframe k governs the segment from k to k+1. "hold" keeps k's values until k+1.
export function applyEase(ease: Ease | undefined, t: number): number {
  switch (ease ?? "linear") {
    case "linear":
      return t;
    case "easeIn":
      return t * t * t;
    case "easeOut":
      return 1 - (1 - t) ** 3;
    case "easeInOut":
      return t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
    case "hold":
      return 0;
  }
}

const lerp = (a: number, b: number, t: number): number => a + (b - a) * t;

function toBox(k: Keyframe): Box {
  return { x: k.x, y: k.y, w: k.w, h: k.h, opacity: k.opacity ?? 1 };
}

/** Box at `tMs` (relative to layer start). Pure; clamps before first / after last keyframe. */
export function boxAt(keyframes: Keyframe[], tMs: number): Box {
  const first = keyframes[0];
  if (!first) throw new Error("geometry needs at least one keyframe");
  if (tMs <= first.tMs) return toBox(first);
  for (let i = 0; i < keyframes.length - 1; i++) {
    const a = keyframes[i]!;
    const b = keyframes[i + 1]!;
    const boundary = a.ease === "hold" ? b.tMs - FRAME_MS_SLACK : b.tMs;
    if (tMs < boundary) {
      const p = applyEase(a.ease, Math.max(0, (tMs - a.tMs) / (b.tMs - a.tMs)));
      return {
        x: lerp(a.x, b.x, p),
        y: lerp(a.y, b.y, p),
        w: lerp(a.w, b.w, p),
        h: lerp(a.h, b.h, p),
        opacity: lerp(a.opacity ?? 1, b.opacity ?? 1, p),
      };
    }
  }
  return toBox(keyframes[keyframes.length - 1]!);
}

/**
 * CSS `clip-path` that shows only the part of `box` inside `mask` (both in output-relative
 * units). Percentages are relative to the box, so the result is resolution independent.
 * A mask that misses the box entirely clips everything.
 */
export function clipInset(box: Box, mask: Box): string {
  const pct = (v: number): string => `${(Math.min(1, Math.max(0, v)) * 100).toFixed(4)}%`;
  const top = (mask.y - box.y) / box.h;
  const left = (mask.x - box.x) / box.w;
  const bottom = (box.y + box.h - (mask.y + mask.h)) / box.h;
  const right = (box.x + box.w - (mask.x + mask.w)) / box.w;
  return `inset(${pct(top)} ${pct(right)} ${pct(bottom)} ${pct(left)})`;
}

export interface CropRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface MediaPlacement {
  left: number;
  top: number;
  width: number;
  height: number;
  /** Set for contain-fit, where source outside the crop would otherwise show in the letterbox. */
  clipPath?: string;
}

/**
 * Place a source of `srcW` x `srcH` px inside a box of `boxW` x `boxH` px so that the source
 * sub-rectangle `crop` (source-relative units) is what gets fitted to the box: cover fills the
 * box with the crop region, contain shows the whole crop region. Returned px are relative to
 * the box's top-left; the box itself clips the overflow.
 */
export function placeCropped(
  boxW: number,
  boxH: number,
  srcW: number,
  srcH: number,
  crop: CropRect,
  fit: "cover" | "contain",
  shift?: { dx: number; dy: number; zoom: number },
): MediaPlacement {
  const sx = boxW / (crop.w * srcW);
  const sy = boxH / (crop.h * srcH);
  const s = (fit === "cover" ? Math.max(sx, sy) : Math.min(sx, sy)) * (shift?.zoom ?? 1);
  let cx = crop.x + crop.w / 2;
  let cy = crop.y + crop.h / 2;
  if (shift) {
    const halfW = boxW / (2 * srcW * s);
    const halfH = boxH / (2 * srcH * s);
    cx = Math.max(halfW, Math.min(1 - halfW, cx + shift.dx));
    cy = Math.max(halfH, Math.min(1 - halfH, cy + shift.dy));
  }
  const placement: MediaPlacement = {
    width: srcW * s,
    height: srcH * s,
    left: boxW / 2 - cx * srcW * s,
    top: boxH / 2 - cy * srcH * s,
  };
  if (fit === "contain") {
    const pct = (v: number): string => `${(v * 100).toFixed(4)}%`;
    placement.clipPath = `inset(${pct(crop.y)} ${pct(1 - crop.x - crop.w)} ${pct(1 - crop.y - crop.h)} ${pct(crop.x)})`;
  }
  return placement;
}

export function stabilizationAt(
  track: { zoom: number; keyframes: { tMs: number; dx: number; dy: number }[] } | undefined,
  tMs: number,
): { dx: number; dy: number; zoom: number } | undefined {
  if (!track?.keyframes.length) return undefined;
  const keys = track.keyframes;
  const next = keys.findIndex((k) => k.tMs > tMs);
  if (next <= 0) {
    const { dx, dy } = next === 0 ? keys[0]! : keys[keys.length - 1]!;
    return { dx, dy, zoom: track.zoom };
  }
  const a = keys[next - 1]!;
  const b = keys[next]!;
  const u = (tMs - a.tMs) / (b.tMs - a.tMs);
  return { dx: a.dx + (b.dx - a.dx) * u, dy: a.dy + (b.dy - a.dy) * u, zoom: track.zoom };
}
