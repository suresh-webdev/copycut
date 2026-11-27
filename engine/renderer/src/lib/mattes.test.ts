import { describe, expect, it } from "vitest";
import type { Project, ShapeLayer } from "../../../../packages/schema/ts/project";
import { drawableMatte, matteMask, maskStyle } from "./mattes";
import { findUnsupported } from "./support";

const word = {
  id: "w", type: "text" as const, startMs: 0, endMs: 1000, text: "A&B",
  style: { fontFamily: "Helvetica", sizeRel: 0.3, color: "#FFFFFF", weight: 900 },
};
const clip = {
  id: "c", type: "video_region" as const, startMs: 0, endMs: 1000,
  geometry: { keyframes: [{ tMs: 0, x: 0, y: 0, w: 1, h: 1 }] },
  slot: { slotId: "s", signature: { refFrames: [], minContinuousMs: 1000 }, source: null },
  matte: { layerId: "w" },
};

describe("mattes (ADR 0003)", () => {
  it("draw a text matte as an inline SVG image, escaped, opaque only on the text", () => {
    const m = decodeURIComponent(matteMask(word, false, 100, 50, 0, 30)!);
    expect(m.startsWith('url("data:image/svg+xml;utf8,')).toBe(true);
    expect(m).toContain(">A&amp;B</text>");
    expect(m).toContain('fill="white"');
    expect(m).toContain('style="-webkit-font-smoothing:antialiased"'); // as thin as the drawn text
    expect(m).not.toContain("<mask");
    expect(decodeURIComponent(matteMask(word, true, 100, 50, 0, 30)!)).toContain("<mask"); // inverse
  });

  it("stretch a text matte by scaleY about the text's centre, as the drawn text is", () => {
    const tall = { ...word, style: { ...word.style, scaleY: 1.8 } };
    const m = decodeURIComponent(matteMask(tall, false, 100, 50, 0, 30)!);
    expect(m).toContain('transform="translate(50.0 25.0) scale(1.00000 1.80000) translate(-50.0 -25.0)"');
  });

  it("line the frame-sized mask up with the element's box", () => {
    expect(maskStyle("url(x)", { left: 30, top: 10 }, 100, 50)).toMatchObject({ maskPosition: "-30px -10px", maskSize: "100px 50px" });
  });

  it("refuse a video matte, or a source with blocks a matte cannot draw", () => {
    expect(drawableMatte(word)).toBe(true);
    expect(drawableMatte({ ...word, animation: { in: "fade" } })).toBe(true);
    expect(drawableMatte({ ...word, tracks: { opacity: [{ tMs: 0, v: 0 }], scale: [{ tMs: 0, v: 2 }] } })).toBe(true);
    expect(drawableMatte({ ...word, tracks: { blur: [{ tMs: 0, v: 4 }] } })).toBe(false);
    expect(drawableMatte({ ...word, clip: { shape: "rect" } })).toBe(false);
    expect(drawableMatte({ ...word, blend: "screen" })).toBe(false);
    const project = (layers: unknown[]) => ({ layers }) as unknown as Project;
    expect(findUnsupported(project([clip, word]))).toEqual([]);
    expect(findUnsupported(project([clip, { ...word, animation: { in: "scale_in" } }]))).toEqual([]);
    expect(findUnsupported(project([clip, { ...clip, id: "w", matte: undefined }]))).toEqual([{ layerId: "c", feature: "block:matte" }]);
  });

  const svgAt = (src: Parameters<typeof matteMask>[0], frame: number, inverse = false) =>
    decodeURIComponent(matteMask(src, inverse, 100, 50, frame, 30)!);

  it("draw a static source the same at every frame", () => {
    expect(svgAt(word, 0)).toBe(svgAt(word, 20));
    expect(svgAt(word, 0)).not.toContain("<g");
  });

  it("follow a text source's in animation at the source's own time", () => {
    const fading = { ...word, startMs: 500, animation: { in: "fade" as const, durationMs: 400 } }; // 12 frames
    expect(svgAt(fading, 15)).toContain('opacity="0.0000"'); // the source's first frame
    expect(svgAt(fading, 21)).toContain('opacity="0.5000"');
    expect(svgAt(fading, 27)).not.toContain("opacity="); // done: fully opaque
    const rising = { ...word, animation: { in: "scale_in" as const, durationMs: 400 } };
    expect(svgAt(rising, 0)).toContain("scale(0.85000)");
    expect(svgAt({ ...word, animation: { in: "typewriter" as const, durationMs: 400 } }, 0)).toContain("></text>");
  });

  it("apply transform and opacity tracks about the anchor, like blockLook", () => {
    const zoom = { ...word, tracks: { scale: [{ tMs: 0, v: 1 }, { tMs: 1000, v: 2 }], opacity: [{ tMs: 0, v: 0.5 }] } };
    const m = svgAt(zoom, 15); // 500 ms (+1 ms slack): scale ~1.5 about the frame centre (50, 25)
    expect(m).toMatch(/translate\(50\.00 25\.00\) rotate\(0\.000\) scale\(1\.50\d+\) translate\(-50\.00 -25\.00\)/);
    expect(m).toContain('opacity="0.5000"');
    expect(svgAt(zoom, 15, true)).toContain('opacity="0.5000"'); // a half-strength hole when inverse
  });

  it("move a shape source with its geometry keyframes", () => {
    const bar: ShapeLayer = {
      id: "b", type: "shape", startMs: 0, endMs: 1000, fill: { kind: "solid", color: "#FFFFFF" },
      geometry: { keyframes: [{ tMs: 0, x: 0, y: 0, w: 0.5, h: 1 }, { tMs: 1000, x: 0.5, y: 0, w: 0.5, h: 1 }] },
    };
    expect(svgAt(bar, 0)).toContain('<rect x="0.0" y="0.0" width="50.0" height="50.0"');
    expect(svgAt(bar, 15)).toContain('<rect x="25.0"');
  });
});
