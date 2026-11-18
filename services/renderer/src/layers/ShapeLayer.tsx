import type React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { ShapeLayer as Shape } from "../../../../packages/schema/ts/project";
import { boxAt } from "../lib/geometry";
import { Blocks } from "./Blocks";

/** A drawn layer (ADR 0003): solid, gradient or grid lines inside its box (default: the frame). */
export const ShapeLayer: React.FC<{ layer: Shape; mask?: string }> = ({ layer, mask }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const b = layer.geometry ? boxAt(layer.geometry.keyframes, (frame / fps) * 1000) : { x: 0, y: 0, w: 1, h: 1, opacity: 1 };
  const box = { left: b.x * width, top: b.y * height, width: b.w * width, height: b.h * height };
  const f = layer.fill;
  let content: React.ReactNode;
  if (f.kind === "grid") {
    const cols = f.cols ?? 1;
    const rows = f.rows ?? 1;
    const lines: React.ReactNode[] = [];
    for (let i = 1; i < cols; i++) lines.push(<line key={`c${i}`} x1={(i * box.width) / cols} y1={0} x2={(i * box.width) / cols} y2={box.height} />);
    for (let j = 1; j < rows; j++) lines.push(<line key={`r${j}`} x1={0} y1={(j * box.height) / rows} x2={box.width} y2={(j * box.height) / rows} />);
    content = (
      <svg width={box.width} height={box.height} style={{ position: "absolute", inset: 0 }} aria-hidden>
        <g stroke={f.color ?? "#FFFFFF"} strokeWidth={(f.width ?? 0.002) * height}>
          {lines}
        </g>
      </svg>
    );
  } else {
    const background =
      f.kind === "gradient" ? `linear-gradient(${f.angle ?? 180}deg, ${(f.colors ?? ["#000000", "#FFFFFF"]).join(", ")})` : (f.color ?? "#FFFFFF");
    content = <div style={{ position: "absolute", inset: 0, background }} />;
  }
  return (
    <Blocks layer={layer} box={box} mask={mask}>
      <div style={{ position: "absolute", inset: 0, opacity: b.opacity }}>{content}</div>
    </Blocks>
  );
};
