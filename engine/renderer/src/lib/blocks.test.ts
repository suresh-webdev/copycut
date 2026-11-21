import { describe, expect, it } from "vitest";
import { blockLook, clipAt, NEUTRAL, trackValue } from "./blocks";

const layer = (over: object) => ({ id: "clip_1", ...over });

describe("tracks (ADR 0003)", () => {
  it("interpolate with the key's ease, hold outside the keys, and are neutral when absent", () => {
    const keys = [
      { tMs: 0, v: 1.25 },
      { tMs: 100, v: 1, ease: "hold" as const },
      { tMs: 200, v: 2 },
    ];
    expect(trackValue(keys, 50, 1)).toBeCloseTo(1.125);
    expect(trackValue(keys, 150, 1)).toBe(1); // hold
    expect(trackValue(keys, 999, 1)).toBe(2);
    expect(trackValue(undefined, 50, NEUTRAL.scale)).toBe(1);
  });

  it("neutral tracks change nothing", () => {
    expect(blockLook(layer({}), 0, 0, 100, 100, 1080, 1920)).toEqual({ opacity: 1 });
  });

  it("transform, filters and opacity become CSS", () => {
    const look = blockLook(
      layer({ tracks: { scale: [{ tMs: 0, v: 1.25 }], blur: [{ tMs: 0, v: 14 }], invert: [{ tMs: 0, v: 1 }], opacity: [{ tMs: 0, v: 0.5 }] } }),
      0, 0, 1080, 1920, 1080, 1920,
    );
    expect(look.transform).toContain("scale(1.25000)");
    expect(look.transformOrigin).toBe("50.000% 50.000%");
    expect(look.filter).toBe("blur(24.89px) invert(1.0000)"); // 14 px at 1080 → 1920 high
    expect(look.opacity).toBe(0.5);
  });

  it("a hold ending on a frame's stored ms does not cover that frame", () => {
    // a 2-frame negative at 30 fps: stored as 0-67 ms (frame 2 = 66.67 ms, rounded half up)
    const neg = layer({ tracks: { invert: [{ tMs: 0, v: 1, ease: "hold" as const }, { tMs: 67, v: 0 }] } });
    const at = (frame: number) => blockLook(neg, (frame / 30) * 1000, frame, 100, 100, 100, 100).filter;
    expect(at(1)).toBe("invert(1.0000)");
    expect(at(2)).toBeUndefined();
  });
});

describe("clip shapes", () => {
  it("open with progress and are absent when fully shown", () => {
    expect(clipAt({ shape: "rect", dir: "left" }, 0.25, 100, 100)).toBe("inset(0 75.000% 0 0)");
    expect(clipAt({ shape: "rect" }, 0.5, 100, 100)).toBe("inset(25.000% 25.000%)");
    expect(clipAt({ shape: "star" }, 1, 100, 100)).toBeUndefined();
    expect(clipAt({ shape: "star" }, 0, 100, 100)).toBe("polygon(0 0, 0 0, 0 0)");
    expect(clipAt({ shape: "star", cx: 0.25 }, 0.5, 100, 100)).toMatch(/^polygon/);
    expect(clipAt({ shape: "tiles", cols: 2, rows: 2, order: [3, 0, 2, 1] }, 0, 100, 100)).toBe(
      "path('M50.000 50.000H100.000V100.000H50.000z')",
    );
  });
});

describe("radial smear", () => {
  it("samples the animated strength and holds the same anchor as the video", () => {
    const clip = layer({ tracks: {
      radialSmear: [{ tMs: 0, v: 0.8, ease: "hold" }, { tMs: 100, v: 0 }],
      anchorX: [{ tMs: 0, v: 0.25 }],
    } });
    expect(blockLook(clip, 50, 1, 100, 100, 100, 100).radialSmear).toEqual({
      amount: 0.8, origin: "25% 50%",
    });
    expect(blockLook(clip, 100, 3, 100, 100, 100, 100).radialSmear).toBeUndefined();
  });
});

describe("slices", () => {
  it("are deterministic per layer, seed and frame, and absent at amount 0", () => {
    const l = layer({ slices: { count: 6, seed: 7 }, tracks: { sliceAmount: [{ tMs: 0, v: 1 }, { tMs: 100, v: 0 }] } });
    const a = blockLook(l, 10, 3, 1000, 500, 1000, 500);
    expect(a.slices).toHaveLength(6);
    expect(a.slices).toEqual(blockLook(l, 10, 3, 1000, 500, 1000, 500).slices);
    expect(blockLook(l, 100, 6, 1000, 500, 1000, 500).slices).toBeUndefined();
  });
});

describe("export overlay (1.1 fades)", () => {
  it("a clip whose only block is an opacity track exports, its hole following the track", async () => {
    const { exportsAsClip, holesAt } = await import("./matte");
    const clip = {
      id: "c1", type: "video_region" as const, startMs: 0, endMs: 1000, zIndex: 0,
      geometry: { keyframes: [{ tMs: 0, x: 0, y: 0, w: 1, h: 1 }] },
      slot: { slotId: "s1", signature: { refFrames: [], minContinuousMs: 1000 }, source: { assetId: "a", inMs: 0, outMs: 1000 } },
      tracks: { opacity: [{ tMs: 0, v: 0 }, { tMs: 400, v: 1 }] },
    };
    const project = { meta: { fps: 25, width: 100, height: 100, durationMs: 1000 }, layers: [clip] } as never;
    expect(exportsAsClip(clip as never)).toBe(true);
    expect(holesAt(project, 5)[0]!.opacity).toBeCloseTo(0.5); // frame 5 = 200 ms
    expect(exportsAsClip({ ...clip, tracks: { ...clip.tracks, scale: [{ tMs: 0, v: 2 }] } } as never)).toBe(false);
  });
});
