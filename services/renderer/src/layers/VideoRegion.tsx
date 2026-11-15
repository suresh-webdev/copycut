import type React from "react";
import { AbsoluteFill, Img, OffthreadVideo, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import type { Asset, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import { boxAt, clipInset } from "../lib/geometry";
import { msToFrame } from "../lib/time";

interface Props {
  layer: VideoRegionLayer;
  assets: Map<string, Asset>;
}

function transitionOpacity(layer: VideoRegionLayer, frame: number, fps: number, total: number): number {
  let o = 1;
  const tin = layer.transitionIn;
  if (tin && tin.type !== "cut" && (tin.durationMs ?? 0) > 0) {
    const d = msToFrame(tin.durationMs ?? 0, fps);
    o *= interpolate(frame, [0, d], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  }
  const tout = layer.transitionOut;
  if (tout && tout.type !== "cut" && (tout.durationMs ?? 0) > 0) {
    const d = msToFrame(tout.durationMs ?? 0, fps);
    o *= interpolate(frame, [total - d, total], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  }
  return o;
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

  const mediaStyle: React.CSSProperties = { width: "100%", height: "100%", objectFit: fit };
  return (
    <div style={style}>
      {asset.kind === "image" ? (
        <Img src={asset.uri} style={mediaStyle} />
      ) : (
        // One asset, one continuous interval (continuity rule): trim to inMs and play straight through.
        <OffthreadVideo src={asset.uri} trimBefore={msToFrame(src.inMs, fps)} muted style={mediaStyle} />
      )}
    </div>
  );
};
