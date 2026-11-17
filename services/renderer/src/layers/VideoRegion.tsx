import type React from "react";
import { AbsoluteFill, Img, OffthreadVideo, useCurrentFrame, useVideoConfig } from "remotion";
import type { Asset, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import { boxAt, clipInset, placeCropped } from "../lib/geometry";
import { transitionOpacity } from "../lib/matte";
import { mediaSrc } from "../lib/media";
import { effectsFilter } from "../lib/support";
import { msToFrame } from "../lib/time";
import { transitionLook } from "../lib/transitions";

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
  const filter =
    [effectsFilter(layer.effects ?? [], tMs), motion.blurPx > 0 ? `blur(${motion.blurPx.toFixed(2)}px)` : ""]
      .filter(Boolean)
      .join(" ") || undefined;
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
    <div style={style}>
      <div style={{ ...fill, overflow: "hidden", filter, clipPath: motion.clipPath, transform: motion.scale !== 1 ? `scale(${motion.scale})` : undefined }}>
        {motion.slices
          ? motion.slices.map((sl, i) => (
              <div key={i} style={{ ...fill, clipPath: `inset(${(sl.top * 100).toFixed(3)}% 0 ${((1 - sl.bottom) * 100).toFixed(3)}% 0)`, transform: `translateX(${sl.dx.toFixed(1)}px)` }}>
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
