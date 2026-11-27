import type React from "react";
import { Blocks } from "./Blocks";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { TextLayer as TextLayerT } from "../../../../packages/schema/ts/project";
import { FONT_SMOOTHING, textLook } from "../lib/textAnim";

export const TextLayer: React.FC<{ layer: TextLayerT; mask?: string }> = ({ layer, mask }) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const s = layer.style;
  const { opacity, dy, scale, letterSpacing, text } = textLook(layer, frame, fps, durationInFrames, height);

  const pos = layer.position ?? { x: 0.5, y: 0.5 };
  // ADR 0003 blocks act on the whole frame: anchors and clip shapes are frame-relative for text
  return (
    <Blocks layer={layer} box={{ left: 0, top: 0, width, height }} mask={mask}>
    <div
      style={{
        position: "absolute",
        left: pos.x * width,
        top: pos.y * height + dy,
        // scaleY stretches the letters about the text's centre (schema `style.scaleY`)
        transform: `translate(-50%, -50%) scale(${scale}, ${scale * (s.scaleY ?? 1)})`,
        whiteSpace: "pre",
        opacity,
        color: s.color,
        // Bundled faces come from lib/fonts.ts. TODO(phase-0): bundle Noto for Indic scripts.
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
        WebkitFontSmoothing: FONT_SMOOTHING,
      }}
    >
      {text}
    </div>
    </Blocks>
  );
};
