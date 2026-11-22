import type React from "react";
import { AbsoluteFill, Freeze, Img, OffthreadVideo, useCurrentFrame, useVideoConfig } from "remotion";

// A 4K HEVC original can take longer than Remotion's default to give one frame (a trip clip
// stalled the whole render); a stalled frame is retried rather than failing the Reel. Constants,
// so the composition stays a pure function of the project JSON.
const FRAME_RETRIES = 2;
const FRAME_TIMEOUT_MS = 120_000;
import type { Asset, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import { boxAt, clipInset, placeCropped, stabilizationAt } from "../lib/geometry";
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
import { blockLook, trackValue } from "../lib/blocks";
import { maskStyle } from "../lib/mattes";
import { MotionSmear, smearFilterId } from "./MotionSmear";
import { EdgeStreak, edgeStreakFilterId } from "./EdgeStreak";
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
 * in engine/footage/look.py): tone tables at `strength` → saturation → blended back toward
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
  mask?: string; // a matte (lib/mattes.ts): the clip shows only through it
}

export const VideoRegion: React.FC<Props> = ({ layer, assets, mask }) => {
  const frame = useCurrentFrame(); // relative to the layer's <Sequence>
  const { fps, width, height } = useVideoConfig();
  const tMs = (frame / fps) * 1000;
  const box = boxAt(layer.geometry.keyframes, tMs);
  const opacity = box.opacity; // fades are opacity tracks (blocks, below)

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
  const turn = layer.geometry.sourceTurn ?? 0;
  const quarterTurn = Math.abs(turn) === 90;
  const [mediaW, mediaH] = quarterTurn ? [boxH, boxW] : [boxW, boxH];
  const blocks = blockLook(layer, tMs, frame, boxW, boxH, width, height); // ADR 0003
  const { edgeStreak } = blocks;
  const filter =
    [effectsFilter(layer.effects ?? [], layer.id),
      edgeStreak ? `url(#${edgeStreakFilterId(layer.id)})` : "",
      blocks.smear ? `url(#${smearFilterId(layer.id)})` : "", blocks.filter ?? ""]
      .filter(Boolean)
      .join(" ") || undefined;
  const { transform, slices } = blocks;
  const correctEffect = (layer.effects ?? []).find((e) => e.type === "color_correct");
  const correct = correctEffect ? colorCorrectParams(correctEffect) : null;
  const lookEffect = (layer.effects ?? []).find((e) => e.type === "color_grade");
  const look = lookEffect ? autoLookParams(lookEffect) : null;
  const trimBefore = msToFrame(src.inMs, fps);
  const lastSourceFrame = Math.max(0, msToFrame(src.outMs, fps) - trimBefore - 1);
  const mappedFrame = layer.timeMap && Math.round(trackValue(layer.timeMap, tMs, 0) * lastSourceFrame);
  const sourceMs = mappedFrame === undefined ? tMs : mappedFrame * 1000 / fps;
  if (src.crop || src.stabilize) {
    // Source-space crop: fit the cropped sub-rectangle (not the whole frame) to the box.
    if (!asset.width || !asset.height) {
      throw new Error(`asset ${asset.id} needs width and height to apply a source crop`);
    }
    const p = placeCropped(mediaW, mediaH, asset.width, asset.height,
      src.crop ?? { x: 0, y: 0, w: 1, h: 1 }, fit, stabilizationAt(src.stabilize, sourceMs));
    mediaStyle = { position: "absolute", maxWidth: "none", objectFit: "fill", ...p };
  }
  const uri = mediaSrc(asset.uri);
  const source =
    asset.kind === "image" ? (
      <Img src={uri} style={mediaStyle} />
    ) : (
      <OffthreadVideo
        src={uri}
        trimBefore={trimBefore}
        muted
        transparent={asset.alpha ?? false}
        style={mediaStyle}
        delayRenderRetries={FRAME_RETRIES}
        delayRenderTimeoutInMilliseconds={FRAME_TIMEOUT_MS}
      />
    );
  // Keep masks and effects on the layer clock. Only the footage follows the source clock.
  const media = mappedFrame === undefined ? source : <Freeze frame={mappedFrame}>{source}</Freeze>;
  const fill: React.CSSProperties = { position: "absolute", inset: 0 };
  const oriented = turn ? (
    <div style={{
      position: "absolute", overflow: "hidden",
      left: (boxW - mediaW) / 2, top: (boxH - mediaH) / 2, width: mediaW, height: mediaH,
      transform: `rotate(${turn}deg)`,
    }}>{media}</div>
  ) : media;
  const radial = blocks.radialSmear;
  const picture = radial ? <>
    {oriented}
    {Array.from({ length: 7 }, (_, i) => (
      <div key={i} style={{
        ...fill, opacity: 1 / (i + 2),
        transform: `scale(${1 + 0.32 * radial.amount * (i + 1) / 7})`,
        transformOrigin: radial.origin,
      }}>{oriented}</div>
    ))}
  </> : oriented;
  // Outer: box, mask and the opacity track. Inner: colour, block filters, clip shape, transform (CSS takes
  // one clip-path per element, so the mask and the transition's shape need one each).
  return (
    <div
      style={{
        ...style, opacity: (style.opacity as number) * blocks.opacity, mixBlendMode: blendMode(layer.blend),
        ...(mask ? maskStyle(mask, { left: box.x * width, top: box.y * height }, width, height) : {}),
      }}
    >
      {edgeStreak ? <EdgeStreak id={layer.id} amount={edgeStreak} width={boxW} /> : null}
      {blocks.smear ? <MotionSmear id={layer.id} {...blocks.smear} /> : null}
      {correct ? <CorrectFilter id={correctFilterId(layer.id)} c={correct} /> : null}
      {look ? <LookFilter id={lookFilterId(layer.id)} look={look} /> : null}
      <div style={{ ...fill, overflow: "hidden", filter, clipPath: blocks.clipPath, transform, transformOrigin: blocks.transformOrigin }}>
        {slices
          ? slices.map((sl, i) => (
              <div key={i} style={{ ...fill, clipPath: sliceClip(sl), transform: `translateX(${sl.dx.toFixed(1)}px)` }}>
                {picture}
              </div>
            ))
          : picture}
      </div>
    </div>
  );
};
