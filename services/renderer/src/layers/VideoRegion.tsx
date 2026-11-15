import type React from "react";
import { AbsoluteFill, Img, OffthreadVideo, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import type { Asset, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import { boxAt, clipInset, placeCropped } from "../lib/geometry";
import { mediaSrc } from "../lib/media";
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
  // silhouette_white: every visible pixel becomes white, alpha is kept (cut-out flash).
  const silhouette = (layer.effects ?? []).some((e) => e.type === "silhouette_white");
  const filter = silhouette ? "brightness(0) invert(1)" : undefined;
  if (src.crop) {
    // Source-space crop: fit the cropped sub-rectangle (not the whole frame) to the box.
    if (!asset.width || !asset.height) {
      throw new Error(`asset ${asset.id} needs width and height to apply a source crop`);
    }
    const p = placeCropped(box.w * width, box.h * height, asset.width, asset.height, src.crop, fit);
    mediaStyle = { position: "absolute", maxWidth: "none", objectFit: "fill", ...p };
  }
  const uri = mediaSrc(asset.uri);
  return (
    <div style={{ ...style, filter }}>
      {asset.kind === "image" ? (
        <Img src={uri} style={mediaStyle} />
      ) : (
        // One asset, one continuous interval (continuity rule): trim to inMs and play straight through.
        <OffthreadVideo
          src={uri}
          trimBefore={msToFrame(src.inMs, fps)}
          muted
          transparent={asset.alpha ?? false}
          style={mediaStyle}
        />
      )}
    </div>
  );
};
