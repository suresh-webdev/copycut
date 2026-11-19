import { describe, expect, it } from "vitest";
import type { Project } from "../../../../packages/schema/ts/project";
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
    const m = decodeURIComponent(matteMask(word, false, 100, 50)!);
    expect(m.startsWith('url("data:image/svg+xml;utf8,')).toBe(true);
    expect(m).toContain(">A&amp;B</text>");
    expect(m).toContain('fill="white"');
    expect(m).not.toContain("<mask");
    expect(decodeURIComponent(matteMask(word, true, 100, 50)!)).toContain("<mask"); // inverse
  });

  it("line the frame-sized mask up with the element's box", () => {
    expect(maskStyle("url(x)", { left: 30, top: 10 }, 100, 50)).toMatchObject({ maskPosition: "-30px -10px", maskSize: "100px 50px" });
  });

  it("refuse a video or animating matte source as unsupported", () => {
    expect(drawableMatte(word)).toBe(true);
    expect(drawableMatte({ ...word, animation: { in: "fade" } })).toBe(false);
    expect(drawableMatte({ ...word, tracks: { opacity: [{ tMs: 0, v: 0 }] } })).toBe(false);
    const project = (layers: unknown[]) => ({ layers }) as unknown as Project;
    expect(findUnsupported(project([clip, word]))).toEqual([]);
    expect(findUnsupported(project([clip, { ...clip, id: "w", matte: undefined }]))).toEqual([{ layerId: "c", feature: "block:matte" }]);
  });
});
