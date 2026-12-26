import type { Layer, ShapeLayer, TextLayer, Tracks } from "../../../../packages/schema/ts/project";
import { NEUTRAL, trackValue } from "./blocks";
import { fontFaceCss } from "./fonts";
import { boxAt } from "./geometry";
import { textCss, textLook } from "./textAnim";
import { FRAME_MS_SLACK, msToFrame } from "./time";

// ADR 0003 mattes: a layer shown only through another one (image-filled text). The matte
// source is drawn into an SVG image (pure: an inline data URI, no network) used as the target's
// CSS mask, at the source's own time so it moves as it would when drawn: text animations,
// shape geometry keyframes, and transform / opacity tracks. A video matte, or a source with
// any other block (filters, clip, slices, blend, smears), is declared unsupported (support.ts).
// A text source is the drawn text's own HTML + CSS in a foreignObject (textCss). An SVG image
// cannot see the document's fonts, so it carries its family's bundled faces itself
// (fontFaceCss, the same data: URLs); without them it drew whatever font the render machine had
// under that name, not the face the drawn text uses.

const esc = (s: string): string =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&apos;");

const MATTE_TRACKS = new Set<keyof Tracks>(["x", "y", "scale", "rotate", "anchorX", "anchorY", "opacity"]);

/** Whether `layer` can serve as a matte. */
export function drawableMatte(layer: Layer): boolean {
  if (layer.type === "video_region") return false;
  if (layer.clip || layer.slices || (layer.blend && layer.blend !== "normal")) return false;
  if (layer.type === "text" && layer.pin) return false; // the SVG matte draws text flat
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

/** The text exactly as TextLayer draws it: the same CSS on an HTML element inside the SVG, so
 * the browser's text layout places both (same baseline snapping, spacing and stretch). */
function textShape(t: TextLayer, frame: number, fps: number, dur: number, w: number, h: number): string {
  const a = textLook(t, frame, fps, dur, h);
  const css = Object.entries({ ...textCss(t, a, w, h), color: "white" })
    .map(([k, v]) => `${k.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}:${v}`)
    .join(";");
  const faces = fontFaceCss(t.style.fontFamily);
  return (
    (faces ? `<style>${faces}</style>` : "") +
    `<foreignObject width="${w}" height="${h}"><div xmlns="http://www.w3.org/1999/xhtml" style="${esc(css)}">${esc(a.text)}</div></foreignObject>`
  );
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
  const draw = (): string => {
    if (source.type === "text") {
      const t = trackTransform(source.tracks, tMs, { left: 0, top: 0, width: w, height: h }, w, h);
      return group(textShape(source, local, fps, dur, w, h), t.transform, t.opacity);
    }
    const sh = source as ShapeLayer;
    const b = shapeBox(sh, tMs, w, h);
    const t = trackTransform(sh.tracks, tMs, b, w, h);
    const rect = `<rect x="${b.left.toFixed(1)}" y="${b.top.toFixed(1)}" width="${b.width.toFixed(1)}" height="${b.height.toFixed(1)}" fill="white"/>`;
    return group(rect, t.transform, t.opacity * b.opacity);
  };
  const body = inverse
    ? // an opaque frame with the source cut out: its alpha inverted over the whole frame (a
      // filter, because Chrome does not paint a foreignObject inside an SVG <mask>)
      `<filter id="inv" filterUnits="userSpaceOnUse" x="0" y="0" width="${w}" height="${h}"><feComponentTransfer>` +
      `<feFuncA type="table" tableValues="1 0"/></feComponentTransfer></filter><g filter="url(#inv)">${draw()}</g>`
    : draw(); // only the source is opaque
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
