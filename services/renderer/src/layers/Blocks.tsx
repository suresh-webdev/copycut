import type React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { Clip, Slices, Tracks } from "../../../../packages/schema/ts/project";
import { blockLook } from "../lib/blocks";

interface Props {
  layer: { id: string; tracks?: Tracks; clip?: Clip; slices?: Slices; blend?: string };
  box: { left: number; top: number; width: number; height: number }; // px
  children: React.ReactNode;
}

/** A layer's ADR 0003 blocks (tracks, clip, slices, blend) applied to its content inside `box`. */
export const Blocks: React.FC<Props> = ({ layer, box, children }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const look = blockLook(layer, (frame / fps) * 1000, frame, box.width, box.height, width, height);
  const fill: React.CSSProperties = { position: "absolute", inset: 0 };
  return (
    <div
      style={{
        position: "absolute", ...box, opacity: look.opacity, filter: look.filter,
        transform: look.transform, transformOrigin: look.transformOrigin, clipPath: look.clipPath,
        mixBlendMode: blendMode(layer.blend),
      }}
    >
      {look.slices
        ? look.slices.map((sl, i) => (
            <div key={i} style={{ ...fill, overflow: "hidden", clipPath: sliceClip(sl), transform: `translateX(${sl.dx.toFixed(1)}px)` }}>
              {children}
            </div>
          ))
        : children}
    </div>
  );
};

export function sliceClip(sl: { top: number; bottom: number }): string {
  return `inset(${(sl.top * 100).toFixed(3)}% 0 ${((1 - sl.bottom) * 100).toFixed(3)}% 0)`;
}

/** schema blend → CSS mix-blend-mode ("add" is CSS "plus-lighter"). */
export function blendMode(blend: string | undefined): React.CSSProperties["mixBlendMode"] {
  if (!blend || blend === "normal") return undefined;
  return (blend === "add" ? "plus-lighter" : blend) as React.CSSProperties["mixBlendMode"];
}
