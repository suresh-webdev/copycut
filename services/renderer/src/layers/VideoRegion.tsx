import type React from "react";
import { AbsoluteFill, Img, OffthreadVideo, useCurrentFrame, useVideoConfig } from "remotion";
import type { Asset, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import { boxAt, clipInset, placeCropped } from "../lib/geometry";
import { transitionOpacity } from "../lib/matte";
import { mediaSrc } from "../lib/media";
import {
  type AutoLook,
  autoLookParams,
  type ColorCorrect,
  colorCorrectParams,
  correctFilterId,
  effectsFilter,
  lookFilterId,
  SKIN_RAMPS,
  tableAt,
} from "../lib/support";
import { msToFrame } from "../lib/time";
import { transitionLook } from "../lib/transitions";
import { blockLook } from "../lib/blocks";
import { blendMode, sliceClip } from "./Blocks";

/**
 * The footage grader's per-clip correction as an SVG filter: per channel
 * out = clamp(in * gain * scale + offset) ** gamma, on sRGB values like the grader's ffmpeg
 * preview (feComponentTransfer clamps each stage to 0-1).
 */
const CorrectFilter: React.FC<{ id: string; c: ColorCorrect }> = ({ id, c }) => (
  <svg width={0} height={0} style={{ position: "absolute" }} aria-hidden>
    <filter id={id} colorInterpolationFilters="sRGB">
      <feComponentTransfer>
        <feFuncR type="linear" slope={c.gains[0] * c.scale} intercept={c.offset} />
        <feFuncG type="linear" slope={c.gains[1] * c.scale} intercept={c.offset} />
        <feFuncB type="linear" slope={c.gains[2] * c.scale} intercept={c.offset} />
      </feComponentTransfer>
      <feComponentTransfer>
        <feFuncR type="gamma" amplitude={1} exponent={c.gamma} offset={0} />
        <feFuncG type="gamma" amplitude={1} exponent={c.gamma} offset={0} />
        <feFuncB type="gamma" amplitude={1} exponent={c.gamma} offset={0} />
      </feComponentTransfer>
    </filter>
  </svg>
);

/**
 * The footage grader's look with skin protected, as an SVG filter (same maths as `apply_look`
 * in services/footage/look.py): tone tables at `strength` → saturation → blended back toward
 * the input where the pixel is skin-coloured. The blend is Porter-Duff "over": the look,
 * with alpha 1 - skinProtect * skinMask, laid over the unlooked picture.
 */
const LookFilter: React.FC<{ id: string; look: AutoLook }> = ({ id, look }) => {
  const sat = 1 + look.strength * (look.saturation - 1);
  const table = (t: number[]) => tableAt(t, look.strength).map((v) => v.toFixed(4)).join(" ");
  return (
    <svg width={0} height={0} style={{ position: "absolute" }} aria-hidden>
      <filter id={id} colorInterpolationFilters="sRGB">
        {SKIN_RAMPS.map((r, i) => (
          <feColorMatrix key={i} in="SourceGraphic" type="matrix" values={alphaRow(r)} result={`skin${i}`} />
        ))}
        <feComposite in="skin0" in2="skin1" operator="in" result="skin01" />
        <feComposite in="skin01" in2="skin2" operator="in" result="skin" />
        <feComponentTransfer in="skin" result="keep">
          <feFuncA type="linear" slope={-look.skinProtect} intercept={1} />
        </feComponentTransfer>
        <feComponentTransfer in="SourceGraphic" result="curved">
          <feFuncR type="table" tableValues={table(look.curves.r)} />
          <feFuncG type="table" tableValues={table(look.curves.g)} />
          <feFuncB type="table" tableValues={table(look.curves.b)} />
        </feComponentTransfer>
        <feColorMatrix in="curved" type="saturate" values={sat.toFixed(4)} result="looked" />
        <feComposite in="looked" in2="keep" operator="in" result="lookKept" />
        <feComposite in="lookKept" in2="SourceGraphic" operator="over" />
      </filter>
    </svg>
  );
};

/** feColorMatrix values with only the alpha row set: A = kr*R + kg*G + kb*B + c. */
function alphaRow([kr, kg, kb, c]: readonly number[]): string {
  return `0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  ${kr} ${kg} ${kb} 0 ${c}`;
}

interface Props {
  layer: VideoRegionLayer;
  assets: Map<string, Asset>;
}

export const VideoRegion: React.FC<Props> = ({ layer, assets }) => {
  const frame = useCurrentFrame(); // relative to the layer's <Sequence>
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const tMs = (frame / fps) * 1000;
  const box = boxAt(layer.geometry.keyframes, tMs);
  const opacity = box.opacity * transitionOpacity(layer, frame, fps, durationInFrames);

  // Optional mask: a clip window in output space. The footage box stays where `geometry` puts
  // it (so cover-fit never rescales the footage) and only the part inside the window shows.
  const clip = layer.mask ? clipInset(box, boxAt(layer.mask.keyframes, tMs)) : undefined;
  const style: React.CSSProperties = {
    position: "absolute",
    left: box.x * width,
    top: box.y * height,
    width: box.w * width,
    height: box.h * height,
    opacity,
    overflow: "hidden",
    clipPath: clip,
  };
  const fit = layer.geometry.fit ?? "cover";
  const src = layer.slot.source;
  const asset = src ? assets.get(src.assetId) : undefined;

  if ((!src || !asset?.uri) && layer.cutout) {
    // An unfilled cut-out draws nothing: a placeholder box would cover the footage below it.
    return null;
  }
  if (!src || !asset?.uri) {
    // Template preview: empty slot placeholder.
    return (
      <div style={{ ...style, background: "#2a2f3a", outline: "2px dashed #5b6475" }}>
        <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", color: "#9aa3b5", fontSize: 28, fontFamily: "sans-serif" }}>
          {layer.slot.slotId}
        </AbsoluteFill>
      </div>
    );
  }

  let mediaStyle: React.CSSProperties = { width: "100%", height: "100%", objectFit: fit };
  const boxW = box.w * width;
  const boxH = box.h * height;
  const motion = transitionLook(layer, frame, fps, durationInFrames, boxW, boxH);
  const blocks = blockLook(layer, tMs, frame, boxW, boxH, width, height); // ADR 0003
  const filter =
    [effectsFilter(layer.effects ?? [], layer.id, tMs), motion.blurPx > 0 ? `blur(${motion.blurPx.toFixed(2)}px)` : "", blocks.filter ?? ""]
      .filter(Boolean)
      .join(" ") || undefined;
  const transform = [blocks.transform ?? "", motion.scale !== 1 ? `scale(${motion.scale})` : ""].filter(Boolean).join(" ") || undefined;
  const slices = blocks.slices ?? motion.slices;
  const correctEffect = (layer.effects ?? []).find((e) => e.type === "color_correct");
  const correct = correctEffect ? colorCorrectParams(correctEffect) : null;
  const lookEffect = (layer.effects ?? []).find((e) => e.type === "color_grade");
  const look = lookEffect ? autoLookParams(lookEffect) : null;
  if (src.crop) {
    // Source-space crop: fit the cropped sub-rectangle (not the whole frame) to the box.
    if (!asset.width || !asset.height) {
      throw new Error(`asset ${asset.id} needs width and height to apply a source crop`);
    }
    const p = placeCropped(box.w * width, box.h * height, asset.width, asset.height, src.crop, fit);
    mediaStyle = { position: "absolute", maxWidth: "none", objectFit: "fill", ...p };
  }
  const uri = mediaSrc(asset.uri);
  const media =
    asset.kind === "image" ? (
      <Img src={uri} style={mediaStyle} />
    ) : (
      // One asset, one continuous interval (continuity rule): trim to inMs and play straight through.
      <OffthreadVideo src={uri} trimBefore={msToFrame(src.inMs, fps)} muted transparent={asset.alpha ?? false} style={mediaStyle} />
    );
  const fill: React.CSSProperties = { position: "absolute", inset: 0 };
  const grid = (layer.effects ?? []).find((e) => e.type === "grid_lines");
  // Outer: box, mask and fade. Inner: effects, the transition's clip, zoom and blur (CSS takes
  // one clip-path per element, so the mask and the transition's shape need one each).
  return (
    <div style={{ ...style, opacity: (style.opacity as number) * blocks.opacity, mixBlendMode: blendMode(layer.blend) }}>
      {correct ? <CorrectFilter id={correctFilterId(layer.id)} c={correct} /> : null}
      {look ? <LookFilter id={lookFilterId(layer.id)} look={look} /> : null}
      <div style={{ ...fill, overflow: "hidden", filter, clipPath: blocks.clipPath ?? motion.clipPath, transform, transformOrigin: blocks.transformOrigin }}>
        {slices
          ? slices.map((sl, i) => (
              <div key={i} style={{ ...fill, clipPath: sliceClip(sl), transform: `translateX(${sl.dx.toFixed(1)}px)` }}>
                {media}
              </div>
            ))
          : media}
      </div>
      {grid ? <GridLines w={boxW} h={boxH} params={grid.params ?? {}} /> : null}
      {motion.flash > 0 ? <div style={{ ...fill, background: "#FFFFFF", opacity: motion.flash }} /> : null}
    </div>
  );
};

/** grid_lines {cols, rows, color, width (of the output height)}: thin lines over the clip. */
const GridLines: React.FC<{ w: number; h: number; params: Record<string, unknown> }> = ({ w, h, params }) => {
  const { height } = useVideoConfig();
  const cols = params["cols"] as number;
  const rows = params["rows"] as number;
  const stroke = (params["width"] as number) * height;
  const lines: React.ReactNode[] = [];
  for (let i = 1; i < cols; i++) lines.push(<line key={`c${i}`} x1={(i * w) / cols} y1={0} x2={(i * w) / cols} y2={h} />);
  for (let j = 1; j < rows; j++) lines.push(<line key={`r${j}`} x1={0} y1={(j * h) / rows} x2={w} y2={(j * h) / rows} />);
  return (
    <svg width={w} height={h} style={{ position: "absolute", inset: 0 }} aria-hidden>
      <g stroke={params["color"] as string} strokeWidth={stroke}>
        {lines}
      </g>
    </svg>
  );
};
