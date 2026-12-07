import type React from "react";
import { Blocks } from "./Blocks";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { TextLayer as TextLayerT } from "../../../../packages/schema/ts/project";
import { textCss, textLook } from "../lib/textAnim";

export const TextLayer: React.FC<{ layer: TextLayerT; mask?: string }> = ({ layer, mask }) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const look = textLook(layer, frame, fps, durationInFrames, height);
  // ADR 0003 blocks act on the whole frame: anchors and clip shapes are frame-relative for text
  return (
    <Blocks layer={layer} box={{ left: 0, top: 0, width, height }} mask={mask}>
      <div style={textCss(layer, look, width, height)}>{look.text}</div>
    </Blocks>
  );
};
