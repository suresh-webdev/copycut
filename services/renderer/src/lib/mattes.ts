import type { Layer, ShapeLayer, TextLayer } from "../../../../packages/schema/ts/project";

// ADR 0003 mattes: a layer shown only through another one (image-filled text). The matte
// source is drawn into an SVG image (pure: an inline data URI, no network) used as the target's
// CSS mask. Text and shape layers can be mattes, drawn from their static style and position;
// a video matte, or a matte source that animates, is declared unsupported (support.ts).

const esc = (s: string): string =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&apos;");

/** Whether `layer` can serve as a matte (drawn statically). */
export function drawableMatte(layer: Layer): boolean {
  if (layer.type === "video_region") return false;
  if (layer.tracks && Object.keys(layer.tracks).length > 0) return false;
  if (layer.type === "text") {
    const a = layer.animation;
    return !a || ((a.in ?? "none") === "none" && (a.out ?? "none") === "none");
  }
  return true;
}

function textShape(t: TextLayer, w: number, h: number, fill: string): string {
  const s = t.style;
  const x = (t.position?.x ?? 0.5) * w;
  const y = (t.position?.y ?? 0.5) * h;
  const size = s.sizeRel * h;
  const family = `${esc(s.fontFamily)}, Noto Sans, sans-serif`;
  return (
    `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" fill="${fill}" font-family="${family}" ` +
    `font-weight="${s.weight ?? 400}" font-style="${s.italic ? "italic" : "normal"}" ` +
    `font-size="${size.toFixed(2)}" letter-spacing="${((s.letterSpacing ?? 0) * size).toFixed(2)}" ` +
    `text-anchor="middle" dominant-baseline="central">${esc(t.text)}</text>`
  );
}

function shapeShape(sh: ShapeLayer, w: number, h: number, fill: string): string {
  const k = sh.geometry?.keyframes[0] ?? { x: 0, y: 0, w: 1, h: 1 };
  return `<rect x="${(k.x * w).toFixed(1)}" y="${(k.y * h).toFixed(1)}" width="${(k.w * w).toFixed(1)}" height="${(k.h * h).toFixed(1)}" fill="${fill}"/>`;
}

/** CSS mask-image (alpha) showing a frame-sized area through `source`, or null when the source
 * cannot be drawn as a matte. `inverse` shows everything but the source. */
export function matteMask(source: Layer, inverse: boolean, w: number, h: number): string | null {
  if (!drawableMatte(source)) return null;
  const draw = (fill: string) => (source.type === "text" ? textShape(source, w, h, fill) : shapeShape(source as ShapeLayer, w, h, fill));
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
