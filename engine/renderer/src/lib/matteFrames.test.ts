import { describe, expect, it } from "vitest";
import type { Asset, Project } from "../../../../packages/schema/ts/project";
import { matteColour, matteFrameAt, matteFrameName, matteFrameStyle } from "./matteFrames";
import { findUnsupported } from "./support";

const clip: Asset = { id: "clip", kind: "video", durationMs: 9000, uri: "clip.mp4", width: 2160, height: 3840 };
const cut: Asset = {
  id: "cut", kind: "video", durationMs: 1000, uri: "mattes/cut", alpha: true,
  matteFrames: { count: 30, fps: 30 }, derivedFrom: { assetId: "clip", offsetMs: 4100 },
};
const assets = (...list: Asset[]) => new Map(list.map((a) => [a.id, a]));

describe("matte frames (ADR 0009)", () => {
  it("names frame i as the footage writer does", () => {
    expect([0, 7, 123456].map(matteFrameName)).toEqual(["000000.png", "000007.png", "123456.png"]);
  });

  it("picks the matte frame of the asset's frame, exactly when the rates are equal", () => {
    const frames = { count: 30, fps: 30 };
    expect([0, 1, 17, 29].map((f) => matteFrameAt(frames, f, 30))).toEqual([0, 1, 17, 29]);
    expect(matteFrameAt(frames, 45, 30)).toBe(29); // held at the end
    expect(matteFrameAt(frames, -2, 30)).toBe(0);
  });

  it("picks the nearest matte frame when the mattes run at another rate", () => {
    expect([0, 1, 2, 3].map((f) => matteFrameAt({ count: 60, fps: 60 }, f, 30))).toEqual([0, 2, 4, 6]);
    expect([0, 1, 2, 3, 4].map((f) => matteFrameAt({ count: 15, fps: 15 }, f, 30))).toEqual([0, 1, 1, 2, 2]);
  });

  it("takes the colour from the original clip, offset in whole frames", () => {
    expect(matteColour(cut, assets(clip, cut), 30)).toEqual({ colour: clip, offsetFrames: 123 });
    expect(matteColour(clip, assets(clip, cut), 30)).toBeNull(); // not a matte-frames asset
  });

  it("masks by luminance, the frame stretched over the whole picture", () => {
    expect(matteFrameStyle("/public/mattes/cut/000003.png")).toEqual({
      maskImage: 'url("/public/mattes/cut/000003.png")', maskSize: "100% 100%", maskRepeat: "no-repeat", maskMode: "luminance",
    });
  });

  it("reports a matte whose colour clip cannot be placed, never draws it opaque", () => {
    const project = (list: Asset[]): Project => ({
      schemaVersion: "1.1", id: "p", kind: "project",
      meta: { durationMs: 1000, fps: 30, width: 1080, height: 1920 },
      background: { type: "solid", color: "#000000" }, assets: list, provenance: { createdBy: "hand" },
      layers: [{
        id: "c", type: "video_region", startMs: 0, endMs: 1000, cutout: { subject: "person" },
        geometry: { keyframes: [{ tMs: 0, x: 0, y: 0, w: 1, h: 1 }] },
        slot: { slotId: "s", signature: { refFrames: [], minContinuousMs: 1000 }, source: { assetId: "cut", inMs: 0, outMs: 1000 } },
      }],
    } as Project);
    expect(findUnsupported(project([clip, cut]))).toEqual([]);
    const { width: _w, ...unsized } = clip;
    expect(findUnsupported(project([unsized as Asset, cut]))).toEqual([{ layerId: "c", feature: "asset:matteFrames" }]);
  });
});
