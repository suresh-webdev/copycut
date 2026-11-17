import { describe, expect, it } from "vitest";
import type { Project, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import himachal from "../../../../templates/himachal_v1.json";
import { exportsAsClip, transitionOpacity } from "./matte";
import { colorGradeFilter, effectsFilter, findUnsupported } from "./support";
import { gridClip, hash01, shapeClip, transitionLook } from "./transitions";

const project = himachal as unknown as Project;
const clip = (over: Partial<VideoRegionLayer>): VideoRegionLayer => ({
  ...(project.layers.find((l) => l.type === "video_region") as VideoRegionLayer),
  ...over,
});
// a 30-frame layer at 30 fps with 10-frame transitions
const at = (layer: VideoRegionLayer, frame: number) => transitionLook(layer, frame, 30, 30, 1000, 500);

describe("motion transitions", () => {
  it("zoom blur peaks at the cut and is gone after its duration", () => {
    const l = clip({ transitionIn: { type: "zoom_blur", durationMs: 333 } });
    expect(at(l, 0).scale).toBeCloseTo(1.25);
    expect(at(l, 0).blurPx).toBeCloseTo(14);
    expect(at(l, 10)).toMatchObject({ scale: 1, blurPx: 0 });
    expect(transitionOpacity(l, 0, 30, 30)).toBe(1); // a motion transition never fades
  });

  it("flash is white at the cut on both sides", () => {
    const l = clip({ transitionIn: { type: "flash", durationMs: 333 }, transitionOut: { type: "flash", durationMs: 333 } });
    expect(at(l, 0).flash).toBe(1);
    expect(at(l, 15).flash).toBe(0);
    expect(at(l, 29).flash).toBe(1);
  });

  it("a grid reveal shows the tiles in the stored order", () => {
    const t = { type: "grid_reveal" as const, durationMs: 400, cols: 2, rows: 2, order: [3, 0, 2, 1] };
    expect(gridClip(t, 0, 100, 100)).toBe("path('M50.0 50.0h50.0v50.0h-50.0z')"); // tile 3 first
    expect(gridClip(t, 0.99, 100, 100).match(/M/g)).toHaveLength(4);
  });

  it("a star wipe grows from the centre and covers the box at the end", () => {
    expect(shapeClip("star", 0, 100, 50)).toContain("50.0px 25.0px");
    const l = clip({ transitionIn: { type: "shape_wipe", durationMs: 333, shape: "star" } });
    expect(at(l, 0).clipPath).toMatch(/^polygon/);
    expect(at(l, 10).clipPath).toBeUndefined();
  });

  it("glitch slices are deterministic and settle", () => {
    const l = clip({ transitionIn: { type: "glitch", durationMs: 333 } });
    expect(at(l, 2).slices).toEqual(at(l, 2).slices);
    expect(at(l, 2).slices).toHaveLength(6);
    expect(at(l, 12).slices).toBeUndefined();
    expect(hash01(1, 2, 3)).toBe(hash01(1, 2, 3));
  });

  it("motion transitions are supported but baked into the export overlay", () => {
    const l = clip({ transitionIn: { type: "glitch", durationMs: 333 }, slot: { ...clip({}).slot, source: { assetId: "a", inMs: 0, outMs: 1000 } } });
    expect(exportsAsClip(l)).toBe(false);
    const p = { ...project, layers: [l] } as Project;
    expect(findUnsupported(p)).toEqual([]);
  });
});

describe("new effects", () => {
  it("invert only inside its window", () => {
    const fx = [{ type: "invert" as const, params: { fromMs: 100, toMs: 200 } }];
    expect(effectsFilter(fx, "x", 50)).toBeUndefined();
    expect(effectsFilter(fx, "x", 150)).toBe("invert(1)");
  });

  it("sepia and black-and-white looks with a strength", () => {
    expect(colorGradeFilter({ type: "color_grade", params: { look: "sepia", strength: 0.8 } })).toBe("sepia(0.8000)");
    expect(colorGradeFilter({ type: "color_grade", params: { look: "bw", strength: 1 } })).toBe("grayscale(1.0000)");
    expect(colorGradeFilter({ type: "color_grade", params: { look: "sepia", strength: 2 } })).toBeNull();
  });
});
