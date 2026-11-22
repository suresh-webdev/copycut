import { describe, expect, it } from "vitest";
import type { Keyframe, Project, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import himachal from "../../../../templates/himachal_v1.json";
import { blockLook, clipAt } from "./blocks";
import { boxAt, clipInset, placeCropped, stabilizationAt } from "./geometry";
import { exportsAsClip, holesAt } from "./matte";
import { scrambleText } from "./scramble";
import {
  autoLookParams,
  colorCorrectParams,
  colorGradeFilter,
  effectsFilter,
  findUnsupported,
  tableAt,
  undeclaredUnsupported,
} from "./support";
import { msToFrame } from "./time";

describe("msToFrame (must match engine/exporter/timecode.py)", () => {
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
    expect(boxAt(kfs, 1998).x).toBe(1);
  });
  it("applies a held mask on the intended frame after millisecond rounding", () => {
    const widths = [
      { tMs: 0, x: 0, y: 0, w: 0.20, h: 1, ease: "hold" as const },
      { tMs: 233, x: 0, y: 0, w: 0.41, h: 1, ease: "hold" as const },
      { tMs: 434, x: 0, y: 0, w: 0.62, h: 1 },
    ];
    expect(boxAt(widths, 6 * 1000 / 30).w).toBe(0.20);
    expect(boxAt(widths, 7 * 1000 / 30).w).toBe(0.41);
    expect(boxAt(widths, 13 * 1000 / 30).w).toBe(0.62);
  });
});

it("shifts the cover window with layer-time interpolation and keeps it inside the video", () => {
  const track = { zoom: 1.2, keyframes: [{ tMs: 0, dx: 0, dy: 0 }, { tMs: 200, dx: 0.1, dy: 0.4 }] };
  const shift = stabilizationAt(track, 100);
  expect(shift?.dx).toBeCloseTo(0.05);
  const p = placeCropped(1080, 1920, 3840, 2160, { x: 0, y: 0, w: 1, h: 1 }, "cover", shift);
  expect(-p.left / p.width).toBeCloseTo(0.418164, 5);
  expect(-p.top / p.height).toBeCloseTo(1 / 6);
  expect(p.top + p.height).toBeCloseTo(1920);
});

describe("unsupported features", () => {
  const base = himachal as unknown as Project;
  it("himachal template is fully supported", () => {
    expect(findUnsupported(base)).toEqual([]);
  });
  it("an undeclared matte is refused, a declared one allowed", () => {
    const p = structuredClone(base);
    // pick a region with no warning of its own (some Himachal layers declare cut-out effects)
    const warned = new Set((p.warnings ?? []).map((w) => w.layerId));
    const region = p.layers.find((l) => l.type === "video_region" && !warned.has(l.id))!;
    const other = p.layers.find((l) => l.id !== region.id)!;
    region.matte = { layerId: other.id }; // mattes are not drawn yet (ADR 0003)
    expect(undeclaredUnsupported(p)).toHaveLength(1);
    p.warnings = [...(p.warnings ?? []), { code: "UNSUPPORTED_EFFECT", layerId: region.id, message: "matte" }];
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

describe("export overlay holes", () => {
  const base = himachal as unknown as Project;
  const filled = (p: Project): Project => ({
    ...p,
    kind: "project",
    layers: p.layers.map((l) =>
      l.type === "video_region" && !l.cutout
        ? { ...l, slot: { ...l.slot, source: { assetId: "a", inMs: 0, outMs: l.endMs - l.startMs } } }
        : l,
    ),
  });

  it("has no holes for empty slots", () => {
    expect(holesAt(base, 0)).toEqual([]);
  });

  it("opens the hero box on frame 0 of a filled project", () => {
    const holes = holesAt(filled(base), 0);
    expect(holes).toHaveLength(1);
    expect(holes[0]).toMatchObject({ x: 0, w: 1, opacity: 1 });
    expect(holes[0]!.y).toBeCloseTo(0.2891);
  });

  it("intersects a region with its mask and fades with transitionIn", () => {
    const p = filled(base);
    const region = p.layers.find((l) => l.type === "video_region" && !l.cutout)!;
    if (region.type !== "video_region") throw new Error("unreachable");
    const masked: VideoRegionLayer = {
      ...region,
      startMs: 0,
      endMs: 1000,
      geometry: { keyframes: [{ tMs: 0, x: 0, y: 0, w: 1, h: 1 }] },
      mask: { keyframes: [{ tMs: 0, x: 0.5, y: 0.25, w: 1, h: 0.5 }] },
      tracks: { opacity: [{ tMs: 0, v: 0 }, { tMs: 1000, v: 1 }] }, // a fade (ADR 0003)
    };
    const holes = holesAt({ ...p, layers: [masked] }, 15);
    expect(holes).toHaveLength(1);
    expect(holes[0]!.x).toBeCloseTo(0.5);
    expect(holes[0]!.w).toBeCloseTo(0.5);
    expect(holes[0]!.h).toBeCloseTo(0.5);
    expect(holes[0]!.opacity).toBeCloseTo(0.5);
  });

  it("never exports cut-outs or footage with effects as clips", () => {
    for (const l of filled(base).layers) {
      if (l.type !== "video_region") continue;
      expect(exportsAsClip(l)).toBe(!l.cutout && (l.effects ?? []).length === 0);
    }
  });

  it("exports a colour-graded clip as a clip, but not one with another effect", () => {
    const region = filled(base).layers.find((l) => l.type === "video_region" && !l.cutout)!;
    if (region.type !== "video_region") throw new Error("unreachable");
    const grade = { type: "color_grade" as const, params: { look: "cinematic", strength: 0.5 } };
    expect(exportsAsClip({ ...region, effects: [grade] })).toBe(true);
    expect(exportsAsClip({ ...region, effects: [grade], tracks: { invert: [{ tMs: 0, v: 1 }] } })).toBe(false);
  });

  it("bakes a region whose box moves into the overlay, but not one that only fades", () => {
    const region = filled(base).layers.find((l) => l.type === "video_region" && !l.cutout)!;
    if (region.type !== "video_region") throw new Error("unreachable");
    const k = region.geometry.keyframes[0];
    const fading: VideoRegionLayer = { ...region, geometry: { keyframes: [k, { ...k, tMs: 500, opacity: 0 }] } };
    const moving: VideoRegionLayer = { ...region, geometry: { keyframes: [k, { ...k, tMs: 500, x: k.x + 0.1 }] } };
    expect(exportsAsClip(fading)).toBe(true);
    expect(exportsAsClip(moving)).toBe(false);
  });

  it("leaves no hole in the overlay for retimed footage", () => {
    const p = filled(base);
    const region = p.layers.find((l) => l.type === "video_region" && !l.cutout)!;
    if (region.type !== "video_region") throw new Error("unreachable");
    region.timeMap = [{ tMs: 0, v: 0, ease: "hold" }, { tMs: 300, v: 1 }];
    expect(exportsAsClip(region)).toBe(false);
    expect(holesAt({ ...p, layers: [region] }, 0)).toEqual([]);
  });
});

describe("color_grade (set_color_strength)", () => {
  const grade = (params: Record<string, unknown>) => ({ type: "color_grade" as const, params });

  it("is the identity at strength 0 and a subtle, fixed look at 1", () => {
    expect(colorGradeFilter(grade({ look: "cinematic", strength: 0 }))).toBe(
      "contrast(1.0000) saturate(1.0000) sepia(0.0000) brightness(1.0000)",
    );
    expect(colorGradeFilter(grade({ look: "cinematic", strength: 1 }))).toBe(
      "contrast(1.1200) saturate(0.9000) sepia(0.0800) brightness(0.9800)",
    );
    expect(colorGradeFilter(grade({ look: "cinematic", strength: 0.5 }))).toBe(
      "contrast(1.0600) saturate(0.9500) sepia(0.0400) brightness(0.9900)",
    );
  });

  it("refuses looks and strengths it cannot reproduce", () => {
    for (const params of [{ look: "teal_orange", strength: 1 }, { look: "cinematic", strength: 2 }, { look: "cinematic" }, {}]) {
      expect(colorGradeFilter(grade(params))).toBeNull();
    }
  });

  it("grades before the silhouette flash (a block, applied after the colour), so it stays white", () => {
    expect(effectsFilter([grade({ look: "cinematic", strength: 1 })], "l1")).toBe(
      "contrast(1.1200) saturate(0.9000) sepia(0.0800) brightness(0.9800)",
    );
    const white = blockLook({ id: "l1", tracks: { brightness: [{ tMs: 0, v: 0 }], invert: [{ tMs: 0, v: 1 }] } }, 0, 0, 10, 10, 10, 10);
    expect(white.filter).toBe("brightness(0.0000) invert(1.0000)");
    expect(effectsFilter([], "l1")).toBeUndefined();
  });

  it("is supported when the editor set it, refused otherwise", () => {
    const p = structuredClone(himachal as unknown as Project);
    const warned = new Set((p.warnings ?? []).map((w) => w.layerId));
    const region = p.layers.find((l) => l.type === "video_region" && !warned.has(l.id))!;
    if (region.type !== "video_region") throw new Error("unreachable");
    region.effects = [grade({ look: "cinematic", strength: 0.7 })];
    expect(findUnsupported(p)).toEqual([]);
    region.effects = [grade({ lut: "film.cube" })];
    expect(undeclaredUnsupported(p)).toEqual([{ layerId: region.id, feature: "effect:color_grade" }]);
  });
});

describe("color_correct (footage grader)", () => {
  const params = { gains: [0.98, 1, 1.02], scale: 1.1, offset: -0.02, gamma: 0.95 };
  const correct = (p: Record<string, unknown>) => ({ type: "color_correct" as const, params: p });

  it("points the CSS filter at the layer's SVG filter, before the look", () => {
    const grade = { type: "color_grade" as const, params: { look: "cinematic", strength: 0 } };
    expect(effectsFilter([correct(params), grade], "feat 04")).toBe(
      "url(#cc-feat_04) contrast(1.0000) saturate(1.0000) sepia(0.0000) brightness(1.0000)",
    );
  });

  it("accepts only the four params inside the schema's bounds", () => {
    expect(colorCorrectParams(correct(params))).toEqual(params);
    for (const bad of [{ ...params, gamma: 3 }, { ...params, gains: [1, 1] }, { ...params, lut: "x" }, {}]) {
      expect(colorCorrectParams(correct(bad))).toBeNull();
    }
  });

  it("is a supported effect, exported as a plain clip", () => {
    const p = structuredClone(himachal as unknown as Project);
    const warned = new Set((p.warnings ?? []).map((w) => w.layerId));
    const region = p.layers.find((l) => l.type === "video_region" && !warned.has(l.id))!;
    if (region.type !== "video_region") throw new Error("unreachable");
    region.effects = [correct(params)];
    expect(findUnsupported(p)).toEqual([]);
    region.slot.source = { assetId: "a", inMs: 0, outMs: region.endMs - region.startMs };
    expect(exportsAsClip(region)).toBe(region.geometry.keyframes.length === 1);
    region.effects = [correct({ ...params, gamma: 9 })];
    expect(undeclaredUnsupported(p)).toEqual([{ layerId: region.id, feature: "effect:color_correct" }]);
  });
});

describe("color_grade auto look (footage grader)", () => {
  const params = {
    look: "golden_warm",
    strength: 0.8,
    curves: { r: [0, 0.55, 1], g: [0, 0.5, 0.98], b: [0.02, 0.45, 0.95] },
    saturation: 1.05,
    skinProtect: 0.6,
  };
  const grade = (p: Record<string, unknown>) => ({ type: "color_grade" as const, params: p });

  it("becomes the layer's SVG look filter, after the correction", () => {
    const correct = { type: "color_correct" as const, params: { gains: [1, 1, 1], scale: 1, offset: 0, gamma: 1 } };
    expect(effectsFilter([correct, grade(params)], "hero")).toBe("url(#cc-hero) url(#lk-hero)");
  });

  it("accepts only well-formed numbers, like the schema", () => {
    expect(autoLookParams(grade(params))?.skinProtect).toBe(0.6);
    for (const bad of [
      { ...params, look: "teal" },
      { ...params, saturation: 2 },
      { ...params, curves: { r: [0, 1], g: [0, 1] } },
      { ...params, curves: { ...params.curves, r: [0, 1.2] } },
      { ...params, extra: 1 },
    ]) {
      expect(autoLookParams(grade(bad))).toBeNull();
    }
  });

  it("scales tables toward the straight line with strength", () => {
    expect(tableAt([0.1, 0.6, 0.9], 0)).toEqual([0, 0.5, 1]);
    expect(tableAt([0.1, 0.6, 0.9], 1)).toEqual([0.1, 0.6, 0.9]);
  });

  it("is supported; an unknown look is still refused", () => {
    const p = structuredClone(himachal as unknown as Project);
    const warned = new Set((p.warnings ?? []).map((w) => w.layerId));
    const region = p.layers.find((l) => l.type === "video_region" && !warned.has(l.id))!;
    if (region.type !== "video_region") throw new Error("unreachable");
    region.effects = [grade(params)];
    expect(findUnsupported(p)).toEqual([]);
    region.effects = [grade({ ...params, saturation: 9 })];
    expect(undeclaredUnsupported(p)).toEqual([{ layerId: region.id, feature: "effect:color_grade" }]);
  });
});

describe("corner wipes", () => {
  it.each([
    ["topLeft", "0.000% 0.000%, 50.000% 0.000%, 0.000% 50.000%"],
    ["topRight", "100.000% 0.000%, 50.000% 0.000%, 100.000% 50.000%"],
    ["bottomLeft", "0.000% 100.000%, 50.000% 100.000%, 0.000% 50.000%"],
    ["bottomRight", "100.000% 100.000%, 50.000% 100.000%, 100.000% 50.000%"],
  ] as const)("opens smoothly from %s", (dir, points) => {
    expect(clipAt({shape: "rect", dir}, 0.25, 1440, 1080)).toBe(`polygon(${points})`);
    expect(clipAt({shape: "rect", dir}, 1, 1440, 1080)).toBeUndefined();
  });
});

describe("directional motion smear", () => {
  it("uses the angle and scales the smear to the output resolution", () => {
    const layer = {
      id: "whip",
      tracks: { motionSmear: [{ tMs: 0, v: 200 }], smearAngle: [{ tMs: 0, v: -30 }] },
    };
    const look = blockLook(layer, 0, 0, 720, 540, 720, 540);
    expect(look.smear?.dx).toBeCloseTo(86.6, 1);
    expect(look.smear?.dy).toBeCloseTo(-50, 1);
    expect(blockLook({ id: "clean" }, 0, 0, 720, 540, 720, 540).smear).toBeUndefined();
  });
});
