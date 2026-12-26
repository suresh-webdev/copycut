import type React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { Clip, Pin, Slices, Tracks } from "../../../../packages/schema/ts/project";
import { blockLook, pinTransform } from "../lib/blocks";
import { MotionSmear, smearFilterId } from "./MotionSmear";
import { EdgeStreak, edgeStreakFilterId } from "./EdgeStreak";
import { maskStyle } from "../lib/mattes";

interface Props {
  layer: { id: string; tracks?: Tracks; clip?: Clip; slices?: Slices; blend?: string; pin?: Pin };
  box: { left: number; top: number; width: number; height: number }; // px
  mask?: string; // a matte (lib/mattes.ts): this layer shows only through it
  children: React.ReactNode;
}

/** A layer's ADR 0003 blocks (tracks, clip, slices, blend) applied to its content inside `box`. */
export const Blocks: React.FC<Props> = ({ layer, box, mask, children }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const look = blockLook(layer, (frame / fps) * 1000, frame, box.width, box.height, width, height);
  const fill: React.CSSProperties = { position: "absolute", inset: 0 };
  // a corner pin places the content itself (a text: its box is the frame); the blocks act on that
  const content = layer.pin ? <div style={{ ...fill, transformOrigin: "0 0", transform: pinTransform(layer.pin, (frame / fps) * 1000, width, height) }}>{children}</div> : children;
  return (
    <div
      style={{
        position: "absolute", ...box, opacity: look.opacity, filter: [look.edgeStreak ? `url(#${edgeStreakFilterId(layer.id)})` : "", look.smear ? `url(#${smearFilterId(layer.id)})` : "", look.filter].filter(Boolean).join(" ") || undefined,
        transform: look.transform, transformOrigin: look.transformOrigin, clipPath: look.clipPath,
        mixBlendMode: blendMode(layer.blend),
        ...(mask ? maskStyle(mask, box, width, height) : {}),
      }}
    >
      {look.edgeStreak ? <EdgeStreak id={layer.id} amount={look.edgeStreak} width={box.width} /> : null}
      {look.smear ? <MotionSmear id={layer.id} {...look.smear} /> : null}
      {look.slices
        ? look.slices.map((sl, i) => (
            <div key={i} style={{ ...fill, overflow: "hidden", clipPath: sliceClip(sl), transform: `translateX(${sl.dx.toFixed(1)}px)` }}>
              {content}
            </div>
          ))
        : content}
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
