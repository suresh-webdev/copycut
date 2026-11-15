import { describe, expect, it } from "vitest";
import type { Keyframe, Project } from "../../../../packages/schema/ts/project";
import himachal from "../../../../templates/himachal_v1.json";
import { boxAt, clipInset, placeCropped } from "./geometry";
import { scrambleText } from "./scramble";
import { findUnsupported, undeclaredUnsupported } from "./support";
import { msToFrame } from "./time";

describe("msToFrame (must match services/exporter/timecode.py)", () => {
  it.each([
    [625, 30, 19],
    [22000, 30, 660],
    [0, 30, 0],
    [1001, 29.97, 30],
    [500, 25, 13],
  ])("%i ms @ %f fps → %i", (ms, fps, frame) => {
    expect(msToFrame(ms, fps)).toBe(frame);
  });
});

describe("boxAt", () => {
  const kfs: Keyframe[] = [
    { tMs: 0, x: 0, y: 0, w: 0.5, h: 0.5, ease: "linear" },
    { tMs: 1000, x: 1, y: 0, w: 0.5, h: 0.5, ease: "hold" },
    { tMs: 2000, x: 0, y: 0, w: 0.5, h: 0.5 },
  ];
  it("clamps and interpolates", () => {
    expect(boxAt(kfs, -5).x).toBe(0);
    expect(boxAt(kfs, 500).x).toBeCloseTo(0.5);
    expect(boxAt(kfs, 5000).x).toBe(0);
  });
  it("hold keeps value until next keyframe", () => {
    expect(boxAt(kfs, 1999).x).toBe(1);
  });
});

describe("unsupported features", () => {
  const base = himachal as unknown as Project;
  it("himachal template is fully supported", () => {
    expect(findUnsupported(base)).toEqual([]);
  });
  it("undeclared wipe is refused, declared one allowed", () => {
    const p = structuredClone(base);
    // pick a region with no warning of its own (some Himachal layers declare cut-out effects)
    const warned = new Set((p.warnings ?? []).map((w) => w.layerId));
    const region = p.layers.find((l) => l.type === "video_region" && !warned.has(l.id))!;
    if (region.type === "video_region") region.transitionIn = { type: "wipe", durationMs: 300 };
    expect(undeclaredUnsupported(p)).toHaveLength(1);
    p.warnings = [...(p.warnings ?? []), { code: "UNSUPPORTED_EFFECT", layerId: region.id, message: "wipe" }];
    expect(undeclaredUnsupported(p)).toHaveLength(0);
  });
});

describe("clipInset (mask)", () => {
  const box = { x: 0, y: 0.25, w: 1, h: 0.5, opacity: 1 };
  it("full mask clips nothing", () => {
    expect(clipInset(box, box)).toBe("inset(0.0000% 0.0000% 0.0000% 0.0000%)");
  });
  it("centred half-height mask clips a quarter of the box top and bottom", () => {
    expect(clipInset(box, { ...box, y: 0.375, h: 0.25 })).toBe("inset(25.0000% 0.0000% 25.0000% 0.0000%)");
  });
  it("mask larger than the box is clamped", () => {
    expect(clipInset(box, { x: -1, y: -1, w: 3, h: 3, opacity: 1 })).toBe("inset(0.0000% 0.0000% 0.0000% 0.0000%)");
  });
});

describe("scrambleText", () => {
  it("is deterministic, keeps length and resolves to the final text", () => {
    const a = scrambleText("HIMACHAL", 200, 1400);
    expect(a).toBe(scrambleText("HIMACHAL", 200, 1400));
    expect(a).toHaveLength(8);
    expect(a).not.toBe("HIMACHAL");
    expect(scrambleText("HIMACHAL", 1400, 1400)).toBe("HIMACHAL");
    expect(scrambleText("HIMACHAL", 50, 0)).toBe("HIMACHAL");
  });
  it("locks characters progressively and keeps spaces", () => {
    const locked = (t: number): number => [...scrambleText("AB CD EF", t, 1000)].filter((c, i) => c === "AB CD EF"[i]).length;
    expect(scrambleText("AB CD EF", 0, 1000)[2]).toBe(" ");
    expect(locked(990)).toBeGreaterThanOrEqual(locked(500));
  });
});

describe("himachal template timing", () => {
  const p = himachal as unknown as Project;
  it("every layer starts and ends on a whole frame", () => {
    for (const l of p.layers) {
      for (const ms of [l.startMs, l.endMs]) {
        expect(Math.abs(ms - (msToFrame(ms, p.meta.fps) * 1000) / p.meta.fps)).toBeLessThan(0.51);
      }
    }
  });
});

describe("placeCropped (slot.source.crop)", () => {
  it("full-frame crop behaves like plain cover", () => {
    // 1920x1080 source into a 540x540 box: height governs, 960 px wide, centred
    const p = placeCropped(540, 540, 1920, 1080, { x: 0, y: 0, w: 1, h: 1 }, "cover");
    expect(p.height).toBeCloseTo(540);
    expect(p.width).toBeCloseTo(960);
    expect(p.left).toBeCloseTo(-210);
    expect(p.top).toBeCloseTo(0);
  });
  it("crop with the same aspect as the box maps exactly onto it", () => {
    // band rows 370-910 of a 720x1280 frame into a 720x540 box → source shown 1:1, shifted up
    const p = placeCropped(720, 540, 720, 1280, { x: 0, y: 370 / 1280, w: 1, h: 540 / 1280 }, "cover");
    expect(p.width).toBeCloseTo(720);
    expect(p.height).toBeCloseTo(1280);
    expect(p.left).toBeCloseTo(0);
    expect(p.top).toBeCloseTo(-370);
  });
  it("contain shows the whole crop and clips the rest of the source", () => {
    const p = placeCropped(400, 400, 1000, 1000, { x: 0.25, y: 0, w: 0.5, h: 1 }, "contain");
    expect(p.height).toBeCloseTo(400);
    expect(p.clipPath).toBe("inset(0.0000% 25.0000% 0.0000% 25.0000%)");
  });
});
