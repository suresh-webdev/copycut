import type React from "react";
import { Blocks } from "./Blocks";
import { interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import type { TextLayer as TextLayerT } from "../../../../packages/schema/ts/project";
import { scrambleText } from "../lib/scramble";
import { msToFrame } from "../lib/time";

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

export const TextLayer: React.FC<{ layer: TextLayerT; mask?: string }> = ({ layer, mask }) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const animMs = layer.animation?.durationMs ?? 400;
  const d = Math.max(1, msToFrame(animMs, fps));
  const pIn = interpolate(frame, [0, d], [0, 1], clamp);
  const pOut = interpolate(frame, [durationInFrames - d, durationInFrames], [0, 1], clamp);

  const s = layer.style;
  let opacity = 1;
  let dy = 0;
  let scale = 1;
  let letterSpacing = s.letterSpacing ?? 0;
  let text = layer.text;

  switch (layer.animation?.in ?? "none") {
    case "fade":
      opacity *= pIn;
      break;
    case "fade_up":
      opacity *= pIn;
      dy += (1 - pIn) * 0.02 * height;
      break;
    case "fade_down":
      opacity *= pIn;
      dy -= (1 - pIn) * 0.02 * height;
      break;
    case "scale_in":
      opacity *= pIn;
      scale *= 0.85 + 0.15 * pIn;
      break;
    case "typewriter":
      text = text.slice(0, Math.round(text.length * pIn));
      break;
    case "scramble":
      text = scrambleText(text, (frame / fps) * 1000, animMs);
      break;
    case "letter_spread":
      opacity *= pIn;
      letterSpacing -= (1 - pIn) * 0.15; // letters start tight and spread to the final spacing
      break;
    case "none":
      break;
  }
  switch (layer.animation?.out ?? "none") {
    case "fade":
      opacity *= 1 - pOut;
      break;
    case "fade_up":
      opacity *= 1 - pOut;
      dy -= pOut * 0.02 * height;
      break;
    case "fade_down":
      opacity *= 1 - pOut;
      dy += pOut * 0.02 * height;
      break;
    case "scale_out":
      opacity *= 1 - pOut;
      scale *= 1 + 0.1 * pOut;
      break;
    case "none":
      break;
  }

  const pos = layer.position ?? { x: 0.5, y: 0.5 };
  // ADR 0003 blocks act on the whole frame: anchors and clip shapes are frame-relative for text
  return (
    <Blocks layer={layer} box={{ left: 0, top: 0, width, height }} mask={mask}>
    <div
      style={{
        position: "absolute",
        left: pos.x * width,
        top: pos.y * height + dy,
        transform: `translate(-50%, -50%) scale(${scale})`,
        whiteSpace: "pre",
        opacity,
        color: s.color,
        // TODO(phase-0): load curated fonts (incl. Noto for Indic scripts) via @remotion/fonts.
        fontFamily: `"${s.fontFamily}", "Noto Sans", sans-serif`,
        fontWeight: s.weight ?? 400,
        fontStyle: s.italic ? "italic" : "normal",
        fontSize: s.sizeRel * height,
        letterSpacing: `${letterSpacing}em`,
        // CSS adds the spacing after the last glyph too; pad the left side by the same amount so
        // `position` is the centre of the visible ink, not of ink + trailing gap.
        paddingLeft: `${Math.max(0, letterSpacing)}em`,
        textAlign: s.align ?? "center",
        lineHeight: 1,
      }}
    >
      {text}
    </div>
    </Blocks>
  );
};
