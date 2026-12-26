import type React from "react";
import type { TextLayer } from "../../../../packages/schema/ts/project";
import { scrambleText } from "./scramble";
import { msToFrame } from "./time";

export interface TextLook {
  opacity: number;
  dy: number; // px, added to the text's centre
  scale: number; // about the text's centre
  letterSpacing: number; // em
  text: string;
}

const clamp01 = (v: number): number => Math.min(1, Math.max(0, v));

/** The text's in/out animation at `frame` (layer frame) of a `durationInFrames` layer. Shared
 * by the drawn text and a text matte so both move identically. */
export function textLook(layer: TextLayer, frame: number, fps: number, durationInFrames: number, height: number): TextLook {
  const animMs = layer.animation?.durationMs ?? 400;
  const d = Math.max(1, msToFrame(animMs, fps));
  const pIn = clamp01(frame / d);
  const pOut = clamp01((frame - (durationInFrames - d)) / d);
  const look: TextLook = { opacity: 1, dy: 0, scale: 1, letterSpacing: layer.style.letterSpacing ?? 0, text: layer.text };

  switch (layer.animation?.in ?? "none") {
    case "fade":
      look.opacity *= pIn;
      break;
    case "fade_up":
      look.opacity *= pIn;
      look.dy += (1 - pIn) * 0.02 * height;
      break;
    case "fade_down":
      look.opacity *= pIn;
      look.dy -= (1 - pIn) * 0.02 * height;
      break;
    case "scale_in":
      look.opacity *= pIn;
      look.scale *= 0.85 + 0.15 * pIn;
      break;
    case "typewriter":
      look.text = look.text.slice(0, Math.round(look.text.length * pIn));
      break;
    case "scramble":
      look.text = scrambleText(look.text, (frame / fps) * 1000, animMs);
      break;
    case "letter_spread":
      look.opacity *= pIn;
      look.letterSpacing -= (1 - pIn) * 0.15; // letters start tight and spread to the final spacing
      break;
    case "none":
      break;
  }
  switch (layer.animation?.out ?? "none") {
    case "fade":
      look.opacity *= 1 - pOut;
      break;
    case "fade_up":
      look.opacity *= 1 - pOut;
      look.dy -= pOut * 0.02 * height;
      break;
    case "fade_down":
      look.opacity *= 1 - pOut;
      look.dy += pOut * 0.02 * height;
      break;
    case "scale_out":
      look.opacity *= 1 - pOut;
      look.scale *= 1 + 0.1 * pOut;
      break;
    case "none":
      break;
  }
  return look;
}

/** The CSS that draws a text layer with `look` in a `width` x `height` frame. The drawn text and
 * a text matte both use exactly this, so they are laid out by the same engine with the same
 * numbers (an SVG `<text>` set from the same values landed a pixel off at some sizes). */
export function textCss(layer: TextLayer, look: TextLook, width: number, height: number): React.CSSProperties {
  const s = layer.style;
  const pos = layer.position ?? { x: 0.5, y: 0.5 };
  return {
    position: "absolute",
    left: `${pos.x * width}px`,
    top: `${pos.y * height + look.dy}px`,
    // scaleY stretches the letters about the text's centre (schema `style.scaleY`)
    transform: `translate(-50%, -50%) scale(${look.scale}, ${look.scale * (s.scaleY ?? 1)})`,
    whiteSpace: "pre",
    opacity: look.opacity,
    color: s.color,
    // Bundled faces come from lib/fonts.ts. TODO(phase-0): bundle Noto for Indic scripts.
    fontFamily: `"${s.fontFamily}", "Noto Sans", sans-serif`,
    fontWeight: s.weight ?? 400,
    fontStyle: s.italic ? "italic" : "normal",
    fontSize: `${s.sizeRel * height}px`,
    letterSpacing: `${look.letterSpacing}em`,
    // CSS adds the spacing after the last glyph too; pad the left side by the same amount so
    // `position` is the centre of the visible ink, not of ink + trailing gap.
    paddingLeft: `${Math.max(0, look.letterSpacing)}em`,
    textAlign: s.align ?? "center",
    lineHeight: 1,
    WebkitFontSmoothing: FONT_SMOOTHING,
    // schema `style.outlineRel`: only the letters' outline, in the text's colour (the fill is
    // switched off by its own property: a text matte sets `color` itself)
    ...(s.outlineRel ? { WebkitTextFillColor: "transparent", WebkitTextStroke: `${s.outlineRel * height}px ${s.color}` } : {}),
  };
}

/** `-webkit-font-smoothing` for every text, drawn or matte: macOS Chrome's default thickens glyphs
 * (5-7% more ink, ~25% on hairline scripts) and phones / Linux render workers do not. */
export const FONT_SMOOTHING = "antialiased";
