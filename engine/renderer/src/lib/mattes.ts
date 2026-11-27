import type { Layer, ShapeLayer, TextLayer, Tracks } from "../../../../packages/schema/ts/project";
import { NEUTRAL, trackValue } from "./blocks";
import { boxAt } from "./geometry";
import { FONT_SMOOTHING, textLook } from "./textAnim";
import { FRAME_MS_SLACK, msToFrame } from "./time";

// ADR 0003 mattes: a layer shown only through another one (image-filled text). The matte
// source is drawn into an SVG image (pure: an inline data URI, no network) used as the target's
// CSS mask, at the source's own time so it moves as it would when drawn: text animations,
// shape geometry keyframes, and transform / opacity tracks. A video matte, or a source with
// any other block (filters, clip, slices, blend, smears), is declared unsupported (support.ts).

const esc = (s: string): string =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&apos;");

const MATTE_TRACKS = new Set<keyof Tracks>(["x", "y", "scale", "rotate", "anchorX", "anchorY", "opacity"]);

/** Whether `layer` can serve as a matte. */
export function drawableMatte(layer: Layer): boolean {
  if (layer.type === "video_region") return false;
  if (layer.clip || layer.slices || (layer.blend && layer.blend !== "normal")) return false;
  if (layer.type === "shape" && layer.geometry?.sourceTurn) return false;
  return Object.entries(layer.tracks ?? {}).every(([k, keys]) => !keys?.length || MATTE_TRACKS.has(k as keyof Tracks));
}

interface Box { left: number; top: number; width: number; height: number }

/** The source's transform tracks as an SVG transform (same maths as blockLook's CSS: translate,
 * rotate, scale about the anchor inside `box`), and its track opacity. */
function trackTransform(tracks: Tracks | undefined, tMs: number, box: Box, w: number, h: number): { transform: string; opacity: number } {
  const v = (k: keyof Tracks) => trackValue(tracks?.[k], tMs + FRAME_MS_SLACK, NEUTRAL[k]);
  const [x, y, scale, rotate] = [v("x"), v("y"), v("scale"), v("rotate")];
  if (x === 0 && y === 0 && scale === 1 && rotate === 0) return { transform: "", opacity: v("opacity") };
  const ox = box.left + v("anchorX") * box.width;
  const oy = box.top + v("anchorY") * box.height;
  const transform =
    `translate(${(ox + x * w).toFixed(2)} ${(oy + y * h).toFixed(2)}) rotate(${rotate.toFixed(3)}) ` +
    `scale(${scale.toFixed(5)}) translate(${(-ox).toFixed(2)} ${(-oy).toFixed(2)})`;
  return { transform, opacity: v("opacity") };
}

function textShape(t: TextLayer, frame: number, fps: number, dur: number, w: number, h: number, fill: string): string {
  const s = t.style;
  const a = textLook(t, frame, fps, dur, h);
  const x = (t.position?.x ?? 0.5) * w;
  const y = (t.position?.y ?? 0.5) * h + a.dy;
  const size = s.sizeRel * h;
  const family = `${esc(s.fontFamily)}, Noto Sans, sans-serif`;
  const text =
    `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" fill="${fill}" font-family="${family}" ` +
    `font-weight="${s.weight ?? 400}" font-style="${s.italic ? "italic" : "normal"}" ` +
    `font-size="${size.toFixed(2)}" letter-spacing="${(a.letterSpacing * size).toFixed(2)}" ` +
    `text-anchor="middle" dominant-baseline="central" style="-webkit-font-smoothing:${FONT_SMOOTHING}">${esc(a.text)}</text>`;
  const sy = a.scale * (s.scaleY ?? 1); // the drawn text's vertical stretch, same centre
  const k = sy === a.scale ? a.scale.toFixed(5) : `${a.scale.toFixed(5)} ${sy.toFixed(5)}`;
  const inner = a.scale === 1 && sy === 1 ? text
    : `<g transform="translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${k}) translate(${(-x).toFixed(1)} ${(-y).toFixed(1)})">${text}</g>`;
  return group(inner, "", a.opacity);
}

function shapeBox(sh: ShapeLayer, tMs: number, w: number, h: number): Box & { opacity: number } {
  const b = sh.geometry ? boxAt(sh.geometry.keyframes, tMs) : { x: 0, y: 0, w: 1, h: 1, opacity: 1 };
  return { left: b.x * w, top: b.y * h, width: b.w * w, height: b.h * h, opacity: b.opacity ?? 1 };
}

function group(body: string, transform: string, opacity: number): string {
  if (!transform && opacity >= 1) return body;
  const t = transform ? ` transform="${transform}"` : "";
  const o = opacity < 1 ? ` opacity="${Math.max(0, opacity).toFixed(4)}"` : "";
  return `<g${t}${o}>${body}</g>`;
}

/** CSS mask-image (alpha) showing a frame-sized area through `source` as it is at the
 * composition's `frame`, or null when the source cannot be drawn as a matte. `inverse` shows
 * everything but the source. */
export function matteMask(source: Layer, inverse: boolean, w: number, h: number, frame: number, fps: number): string | null {
  if (!drawableMatte(source)) return null;
  const from = msToFrame(source.startMs, fps);
  const dur = Math.max(1, msToFrame(source.endMs, fps) - from);
  const local = frame - from; // the source's own frame, as its Sequence would see it
  const tMs = (local / fps) * 1000;
  const draw = (fill: string): string => {
    if (source.type === "text") {
      const t = trackTransform(source.tracks, tMs, { left: 0, top: 0, width: w, height: h }, w, h);
      return group(textShape(source, local, fps, dur, w, h, fill), t.transform, t.opacity);
    }
    const sh = source as ShapeLayer;
    const b = shapeBox(sh, tMs, w, h);
    const t = trackTransform(sh.tracks, tMs, b, w, h);
    const rect = `<rect x="${b.left.toFixed(1)}" y="${b.top.toFixed(1)}" width="${b.width.toFixed(1)}" height="${b.height.toFixed(1)}" fill="${fill}"/>`;
    return group(rect, t.transform, t.opacity * b.opacity);
  };
  const body = inverse
    ? // an opaque frame with the source cut out (an SVG-internal luminance mask)
      `<mask id="m"><rect width="${w}" height="${h}" fill="white"/>${draw("black")}</mask><rect width="${w}" height="${h}" fill="white" mask="url(#m)"/>`
    : draw("white"); // only the source is opaque
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${body}</svg>`;
  return `url("data:image/svg+xml;utf8,${encodeURIComponent(svg)}")`;
}

/** Mask CSS for an element at `box` (px) inside a w x h frame: the frame-sized mask lines up. */
export function maskStyle(mask: string, box: { left: number; top: number }, w: number, h: number): Record<string, string> {
  return {
    maskImage: mask, WebkitMaskImage: mask,
    maskSize: `${w}px ${h}px`, WebkitMaskSize: `${w}px ${h}px`,
    maskPosition: `${-box.left}px ${-box.top}px`, WebkitMaskPosition: `${-box.left}px ${-box.top}px`,
    maskRepeat: "no-repeat", WebkitMaskRepeat: "no-repeat",
  };
}
