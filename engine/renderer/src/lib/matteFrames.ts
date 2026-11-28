import type { Asset } from "../../../../packages/schema/ts/project";
import { msToFrame } from "./time";

// ADR 0009 cut-outs: the asset is only a matte, a folder of grey PNG frames (white = subject);
// the colour is the clip it derives from. Pure. The frame naming and the frame arithmetic MUST
// match engine/footage `matte.frame_name` and the phone's `RenderPlan.kt` (matteFrameAt).

/** File name of matte frame `index` inside the asset's folder. */
export function matteFrameName(index: number): string {
  return `${String(index).padStart(6, "0")}.png`;
}

/** The matte frame for the asset's own frame `assetFrame` (counted at the composition's `fps`):
 * the nearest one at the mattes' rate, held at both ends. */
export function matteFrameAt(frames: { count: number; fps: number }, assetFrame: number, fps: number): number {
  return Math.min(frames.count - 1, Math.max(0, Math.round((assetFrame * frames.fps) / fps)));
}

export interface MatteColour {
  colour: Asset;
  /** Whole frames of the colour clip before the matte asset's time 0. */
  offsetFrames: number;
}

/** Where a matte-frames asset's colour comes from, or null when it cannot be drawn: the clip
 * must be a video with a uri and its size (the matte is stretched over its whole picture). */
export function matteColour(asset: Asset, assets: Map<string, Asset>, fps: number): MatteColour | null {
  const colour = asset.derivedFrom ? assets.get(asset.derivedFrom.assetId) : undefined;
  if (!asset.matteFrames || !asset.uri || !colour?.uri || colour.kind !== "video" || !colour.width || !colour.height) return null;
  return { colour, offsetFrames: msToFrame(asset.derivedFrom?.offsetMs ?? 0, fps) };
}

/** CSS that shows an element only through the matte frame at `url`, stretched over its box;
 * the grey level is the coverage (luminance mask). */
export function matteFrameStyle(url: string): Record<string, string> {
  return { maskImage: `url("${url}")`, maskSize: "100% 100%", maskRepeat: "no-repeat", maskMode: "luminance" };
}
